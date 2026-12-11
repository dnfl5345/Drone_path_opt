"""현장 운용 – 기체 연결 · 비행 전 점검 · 미션 탑재(대조) · 비행 중 실시간 분석 · 비행 후 보고 (X650 / ArduCopter).

현장에서의 흐름
  1. 계획      dpo.field.plan → 미션(.waypoints)·지오펜스·예상 소모
  2. 연결      텔레메트리(COMx 57600, 또는 지상국이 넘겨주는 UDP)로 기체에 붙는다. 우리 시스템 ID 는 250 (지상국 255 와 공존)
  3. 점검      GPS(RTK Fixed)·홈 위치·배터리·안전 매개변수(FENCE·BATT)·경로점 반경을 읽어 판정한다 (매개변수는 쓰지 않는다)
  4. 탑재      미션(+선택: 지오펜스)을 올리고 기체에서 다시 내려받아 계획과 한 항목씩 대조한다
               (지상국에서 올린 미션도 '대조'만 따로 할 수 있다)
  5. 비행      시동·이륙·AUTO 전환은 조종사가 한다. 이 프로그램은 기체를 조종하지 않는다
  6. 실시간    위치·배터리를 받아 금지구역 실제 이격(기체 끝 기준), 경로 이탈, 소모 mAh 대 예측, 예상 착륙 잔량,
               GPS 상태를 계산하고 경보를 낸다 (경보는 화면·기록용 – 조치는 조종사)
  7. 비행 후   착지(시동 꺼짐) 하면 계획 대비 실측 보고서를 만든다: 시간·소모·최소 이격·경로 이탈·경보, 모델 보정 비율

같은 분석기(Monitor)를 세 가지 입력에 쓴다
  Link      실기체 (pymavlink)
  FieldSim  모의 기체 (리허설: 같은 MAVLink 절차, 고장 주입 가능)
  Replay    비행 로그(.BIN) 재생 – 지난 비행을 실시간처럼 다시 분석
"""
from __future__ import annotations

import json
import math
import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from . import field as F

os.environ.setdefault("MAVLINK20", "1")      # 미션 종류(지오펜스) 필드는 MAVLink 2 에만 있다 (pymavlink 를 불러오기 전에)
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")   # pymavlink 기본값은 all (모든 방언) – 이 프로그램은 ArduPilot 방언만 씀

SYSID_GCS = 250
COPTER_MODES = {0: "STABILIZE", 2: "ALT_HOLD", 3: "AUTO", 4: "GUIDED", 5: "LOITER", 6: "RTL", 9: "LAND", 16: "POSHOLD", 17: "BRAKE",
                21: "SMART_RTL"}
FIX = {0: "없음", 1: "없음", 2: "2D", 3: "3D", 4: "DGPS", 5: "RTK Float", 6: "RTK Fixed"}
FENCE_EXCL, FENCE_INCL = 5002, 5001
MT_MISSION, MT_FENCE = 0, 1


# =============================================================================== 계획 (분석 기준)
@dataclass
class Zone:
    name: str
    poly: list           # [(x, y)] 출발점 기준 m
    margin: float


@dataclass
class FlightPlan:
    """실시간 분석의 기준. 현장 모드 계획 결과(from_plan) 또는 로그 속 미션(from_mission)에서 만든다."""
    frame: F.Frame
    path_ll: list                    # 미션 경로 [홈, 경로점…] (위도, 경도)
    alt: float
    speed: float
    end: str                         # 'rtl' | 'land'
    zones: list
    radius: float = F.X650_FIELD["radius_m"]
    tracking: float = F.X650_FIELD["tracking_m"]
    capacity: float = 10000.0
    start_mah: float | None = None   # 이륙 때 남은 mAh (None 이면 기체 값 사용)
    reserve_pct: float = 20.0
    name: str = "plan"
    items: list = dc_field(default_factory=list)       # 올릴 미션 항목 (field.mission_items 형식)
    fence: list = dc_field(default_factory=list)       # 올릴 지오펜스 [(inclusion, [(lat, lon)…])]
    wind: tuple | None = None                          # 계획에 쓴 바람 (북, 동) – 예측 곡선·상한을 계획과 같게
    conf: float = 95.0
    wind_sd: float | None = None
    over: list = dc_field(default_factory=list)        # 위로 넘는 장애물 [(Zone, 꼭대기 높이 m)] – 그 위에서는 고도로 이격 감시
    vmargin: float = 2.0

    def __post_init__(self):
        self.path = [self.frame.xy(*p) for p in self.path_ll]
        self.legs = [math.dist(a, b) for a, b in zip(self.path[:-1], self.path[1:])]
        self.cum = [0.0]
        for L in self.legs:
            self.cum.append(self.cum[-1] + L)
        hd = [(math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) + 360) % 360 for a, b in zip(self.path[:-1], self.path[1:])]
        self.pred = F.predict(self.legs, self.alt, self.speed, end=self.end, headings=hd, wind=self.wind, conf=self.conf, wind_sd=self.wind_sd)
        m = F.X650_FIELD
        # 예측 누적 소모 곡선: 진행 거리 s → (시간, mAh). 이륙 끝 = s 0, 마지막 경로점 = s 끝
        self.t_leg0 = [self.pred["takeoff_s"]]
        for t in self.pred["leg_s"]:
            self.t_leg0.append(self.t_leg0[-1] + t)
        self.mah_takeoff = m["ground_mah"] / 2 + self.pred["mah"]["takeoff"]
        self.mah_leg0 = [self.mah_takeoff]
        for t in self.pred["leg_s"]:
            self.mah_leg0.append(self.mah_leg0[-1] + t * m["rate_cruise"])
        from shapely.geometry import LineString, Polygon
        self.zone_geom = [Polygon(z.poly) for z in self.zones]
        self.over_geom = [Polygon(z.poly).buffer(z.margin + self.radius) for z, _ in self.over]
        self.line = LineString(self.path) if len(self.path) > 1 else None

    # 진행 위치 → 예측
    def predicted_at(self, s):
        """진행 거리 s [m] 까지의 예측 (시간 s, 누적 mAh). s 는 이륙 뒤 수평 진행."""
        s = max(0.0, min(s, self.cum[-1]))
        for i, L in enumerate(self.legs):
            if s <= self.cum[i + 1] + 1e-9 or i == len(self.legs) - 1:
                f = 0.0 if L < 1e-9 else (s - self.cum[i]) / L
                f = min(max(f, 0.0), 1.0)
                t = self.t_leg0[i] + f * self.pred["leg_s"][i]
                return t, self.mah_leg0[i] + f * self.pred["leg_s"][i] * F.X650_FIELD["rate_cruise"]
        return self.t_leg0[0], self.mah_takeoff

    @property
    def total_mah(self):
        return self.pred["mah_total"]

    @classmethod
    def from_plan(cls, res: dict, req: dict, name="plan"):
        r = F.parse_request(req)
        # 3차원 계획: 고도는 계획이 고른 값, 위로 넘는 장애물은 수평 이격 감시에서 뺀다 (넘는 동안은 고도로 확인)
        alt = float(res.get("altitude_m", r.alt))
        over = {z["name"] for z in (res.get("three_d") or {}).get("zones", []) if z.get("mode") == "over"}
        zones = [Zone(z.name, z.poly, z.margin) for z in r.zones if z.name not in over]
        over_z = [(Zone(z.name, z.poly, z.margin), z.height) for z in r.zones if z.name in over]
        items = F.mission_items([tuple(p) for p in res["mission_path"]], alt, r.speed, r.round_trip)
        fence = [(p["inclusion"], [tuple(v) for v in p["polygon"]]) for p in res["fence_plan"]["geoFence"]["polygons"]]
        return cls(frame=r.frame, path_ll=[tuple(p) for p in res["mission_path"]], alt=alt, speed=r.speed,
                   end="rtl" if r.round_trip else "land", zones=zones, radius=r.radius, tracking=r.tracking,
                   capacity=r.capacity_mah, start_mah=r.remaining_mah, reserve_pct=r.reserve_pct, name=name, items=items, fence=fence,
                   over=over_z, vmargin=r.vmargin, wind=r.wind, conf=r.conf, wind_sd=r.wind_sd)

    @classmethod
    def from_mission(cls, cmds: list, req: dict | None = None, name="log mission"):
        """기체·로그의 미션 항목 [(seq, cmd, lat, lon, alt, p2)] → 분석 기준. 금지구역은 req(no_fly) 에서."""
        home = next(c for c in cmds if c[0] == 0)
        wps = [c for c in cmds if c[1] == 16 and c[0] > 0]
        spd = next((c[5] for c in cmds if c[1] == 178 and c[5] > 0), 5.0)
        to = next((c for c in cmds if c[1] == 22), None)
        alt = to[4] if to else (wps[0][4] if wps else 10.0)
        end = "rtl" if any(c[1] == 20 for c in cmds) else "land"
        fr = F.Frame(home[2], home[3])
        zones = []
        cap, start, reserve, radius, tracking = 10000.0, None, 20.0, F.X650_FIELD["radius_m"], F.X650_FIELD["tracking_m"]
        if req:
            dm = float(req.get("default_margin_m", 1.0))
            for i, z in enumerate(req.get("no_fly") or []):
                zones.append(Zone(str(z.get("name", f"Z{i + 1}")), [fr.xy(*p) for p in z["polygon"]], float(z.get("margin_m", dm))))
            b = req.get("battery") or {}
            cap = float(b.get("capacity_mah", cap))
            reserve = float(req.get("reserve_pct", reserve))
            v = req.get("vehicle") or {}
            radius, tracking = float(v.get("radius_m", radius)), float(v.get("tracking_error_m", tracking))
        return cls(frame=fr, path_ll=[(home[2], home[3])] + [(c[2], c[3]) for c in wps], alt=alt, speed=spd, end=end, zones=zones,
                   radius=radius, tracking=tracking, capacity=cap, start_mah=start, reserve_pct=reserve, name=name)


# =============================================================================== 실시간 분석기
LIMITS = dict(clear_warn_extra=0.5,     # 기체 끝 이격이 여유거리 + 0.5 m 아래면 주의 (계획의 경로 이탈 몫을 다 씀)
              xtrack_alarm_extra=0.5,   # 경로 이탈이 (계획 이탈 여유 + 0.5 m) 넘으면 경보
              alt_warn=1.5,             # 순항 고도 차이 [m]
              mah_warn_after_s=25.0,    # 이륙 뒤 이 시간부터 (이륙 직후는 예측 시점이 흔들림) 소모 비율 판정
              link_timeout_s=2.5, airborne_alt=0.5)


class Monitor:
    """기체 표본(sample)을 받아 실시간 지표·경보를 계산하고 비행이 끝나면 보고서를 만든다.

    sample: dict(t [s], lat, lon, alt [m, 홈 기준], mah [FC 누적 소모], armed, mode, fix, seq?, volt?, curr?, wind?)"""

    def __init__(self, plan: FlightPlan, record_dir=None):
        self.p = plan
        self.rec = Path(record_dir) if record_dir else None
        if self.rec:
            self.rec.mkdir(parents=True, exist_ok=True)
            self._csv = open(self.rec / "telemetry.csv", "w", encoding="utf-8")
            self._csv.write("t,lat,lon,alt,mah_used,armed,mode,fix,phase,xtrack,min_tip_clear,progress_m,pred_mah,ratio,proj_end_pct\n")
            self._ev = open(self.rec / "events.jsonl", "w", encoding="utf-8")
        self.reset()

    def reset(self):
        self.t0 = None              # 시동 시각
        self.t_up = None            # 이륙(공중) 시각
        self.t_down = None
        self.mah_arm = None         # 시동 때 FC 누적값
        self.start_mah = self.p.start_mah
        self.s = 0.0                # 진행 거리
        self.k = 0                  # 현재 구간
        self.done = False
        self.state = {}
        self.track = []
        self.events = []
        self.active = {}            # 코드 → (level, msg)
        self.minclear = {z.name: math.inf for z in self.p.zones}
        self.max_xtrack = 0.0
        self.xs = []
        self.alt_dev = 0.0
        self.series = []            # (t, s, mah_used, pred_mah, min_tip)
        self.last = None
        self.report = None
        self.fix_min = None
        self._t_last_wp = None

    # ---------------------------------------------------------------- 보조
    def _event(self, t, level, code, msg):
        e = dict(t=round(t, 2), elapsed=round(t - self.t0, 1) if self.t0 is not None else None, level=level, code=code, msg=msg)
        self.events.append(e)
        if self.rec:
            self._ev.write(json.dumps(e, ensure_ascii=False) + "\n"); self._ev.flush()

    def _alert(self, t, code, level, msg):
        """level None = 해제. 상태가 바뀔 때만 사건으로 남긴다."""
        prev = self.active.get(code)
        if level is None:
            if prev:
                del self.active[code]
                self._event(t, "info", code, "해제: " + prev[1])
            return
        if not prev or prev[0] != level:
            self._event(t, level, code, msg)
        self.active[code] = (level, msg)

    def _progress(self, x, y):
        """경로 위 진행 거리 (뒤로 가지 않게 현재 구간 ±1 에서만 찾는다 – 왕복 경로의 같은 선분 구별)."""
        best = None
        for i in range(max(0, self.k - 1), min(len(self.p.legs), self.k + 3)):
            (ax, ay), (bx, by) = self.p.path[i], self.p.path[i + 1]
            L2 = (bx - ax) ** 2 + (by - ay) ** 2
            u = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / L2))
            d = math.hypot(x - ax - u * (bx - ax), y - ay - u * (by - ay))
            s = self.p.cum[i] + u * math.sqrt(L2)
            if s < self.s - 1.0:            # 뒤로 1 m 넘게 가는 해는 버림
                continue
            if best is None or d < best[0] - 1e-6:
                best = (d, s, i)
        if best is None:
            return None
        d, s, i = best
        self.k, self.s = i, max(self.s, s)
        return d

    # ---------------------------------------------------------------- 갱신
    def update(self, smp: dict) -> dict:
        t = float(smp["t"])
        p = self.p
        armed, alt = bool(smp.get("armed")), float(smp.get("alt") or 0.0)
        mode = smp.get("mode")
        if self.last is not None and self.last.get("mode") != mode and mode is not None and self.t0 is not None:
            self._event(t, "info", "mode", f"비행 모드 {self.last.get('mode')} → {mode}")
        if armed and self.t0 is None and not self.done:
            self.t0, self.mah_arm = t, smp.get("mah")
            if self.start_mah is None and smp.get("remaining_pct") is not None:
                self.start_mah = p.capacity * float(smp["remaining_pct"]) / 100.0
            self._event(t, "info", "arm", "시동")
        airborne = armed and alt > LIMITS["airborne_alt"]
        if airborne and self.t_up is None:
            self.t_up = t
            self._event(t, "info", "takeoff", "이륙")
        if self.t0 is not None and not armed and not self.done:
            self.t_down = t
            self._event(t, "info", "disarm", "착지·시동 꺼짐")
            self.done = True
            self.report = self._make_report()
        x, y = p.frame.xy(smp["lat"], smp["lon"])
        st = dict(t=t, lat=smp["lat"], lon=smp["lon"], alt=round(alt, 2), armed=armed, mode=mode, fix=smp.get("fix"),
                  fix_name=FIX.get(smp.get("fix"), "?"), volt=smp.get("volt"), curr=smp.get("curr"), done=self.done)
        # 단계
        if self.done:
            phase = "비행 종료"
        elif not armed:
            phase = "대기 (시동 전)"
        elif not airborne:
            phase = "시동 · 지상" if self.t_up is None else "착륙 중"
        elif mode in ("RTL", "LAND") or (self.k >= len(p.legs) - 1 and self.s >= p.cum[-1] - 0.5):
            phase = "복귀 · 착륙"
        elif self.t_up is not None and alt < p.alt - 0.7 and self.s < 0.5:
            phase = "이륙 상승"
        else:
            phase = f"경로 비행 (구간 {self.k + 1}/{len(p.legs)})"
        st["phase"] = phase
        st["elapsed"] = round(t - self.t0, 1) if self.t0 is not None else None
        # 이격 (실제 위치 → 금지구역 경계, 기체 끝 = 중심 − 반경)
        from shapely.geometry import Point
        P = Point(x, y)
        clear = {}
        for z, g in zip(p.zones, p.zone_geom):
            dc = 0.0 if g.contains(P) else float(g.exterior.distance(P))
            tip = dc - p.radius
            clear[z.name] = dict(center=round(dc, 2), tip=round(tip, 2), margin=z.margin)
            if airborne:
                self.minclear[z.name] = min(self.minclear[z.name], tip)
                code = f"clear_{z.name}"
                if tip < z.margin:
                    self._alert(t, code, "alarm", f"금지구역 {z.name} 여유 침범: 기체 끝 {tip:.2f} m < 여유 {z.margin:g} m")
                elif tip < z.margin + LIMITS["clear_warn_extra"]:
                    self._alert(t, code, "warn", f"금지구역 {z.name} 접근: 기체 끝 {tip:.2f} m")
                else:
                    self._alert(t, code, None, "")
        # 위로 넘는 장애물: 그 위(수평 여유 안)에 있을 때 꼭대기와의 높이 차이
        vclear = {}
        for (z, h), g in zip(p.over, p.over_geom):
            code = f"vclear_{z.name}"
            if airborne and g.contains(P):
                dv = alt - h
                vclear[z.name] = dict(vertical=round(dv, 2), height=h)
                self.minclear.setdefault("↑" + z.name, math.inf)
                self.minclear["↑" + z.name] = min(self.minclear["↑" + z.name], dv)
                if dv < p.vmargin / 2:
                    self._alert(t, code, "alarm", f"장애물 {z.name} 위 높이 여유 {dv:.1f} m (꼭대기 {h:g} m, 고도 {alt:.1f} m)")
                elif dv < p.vmargin - 0.3:
                    self._alert(t, code, "warn", f"장애물 {z.name} 위 높이 여유 {dv:.1f} m < 계획 {p.vmargin:g} m")
                else:
                    self._alert(t, code, None, "")
            else:
                self._alert(t, code, None, "")
        st["clearance"] = clear
        st["vclear"] = vclear
        st["min_clearance"] = {k: (round(v, 2) if math.isfinite(v) else None) for k, v in self.minclear.items()}
        # 경로 이탈·진행
        xt = None
        if airborne and phase.startswith("경로"):
            xt = self._progress(x, y)
        elif airborne and self.t_up is not None and not phase.startswith("복귀"):
            self._progress(x, y)
        if xt is not None:
            self.max_xtrack = max(self.max_xtrack, xt)
            self.xs.append(xt)
            lim = p.tracking + LIMITS["xtrack_alarm_extra"]
            if xt > lim:
                self._alert(t, "xtrack", "alarm", f"경로 이탈 {xt:.2f} m (> {lim:.1f} m)")
            elif xt > p.tracking:
                self._alert(t, "xtrack", "warn", f"경로 이탈 {xt:.2f} m (계획 여유 {p.tracking:g} m 초과)")
            else:
                self._alert(t, "xtrack", None, "")
            if abs(alt - p.alt) > LIMITS["alt_warn"]:
                self._alert(t, "alt", "warn", f"고도 {alt:.1f} m (계획 {p.alt:g} m)")
            else:
                self._alert(t, "alt", None, "")
        st["xtrack"] = None if xt is None else round(xt, 2)
        st["max_xtrack"] = round(self.max_xtrack, 2)
        st["progress_m"] = round(self.s, 1)
        st["progress_pct"] = round(100 * self.s / p.cum[-1], 1) if p.cum[-1] > 0 else 0.0
        # 배터리
        used = None
        if self.mah_arm is not None and smp.get("mah") is not None:
            used = float(smp["mah"]) - float(self.mah_arm) + F.X650_FIELD["ground_mah"] / 2
        st["mah_used"] = None if used is None else round(used, 1)
        st["mah_pred_total"] = round(p.total_mah, 1)
        st["mah_p95_total"] = round(p.pred["mah_p95"], 1)
        pred_now, ratio, proj_total, proj_end = None, None, None, None
        if self.t_up is not None and self._t_last_wp is None and (self.s >= p.cum[-1] - 0.5 or (airborne and mode in ("RTL", "LAND", "SMART_RTL"))):
            self._t_last_wp, self._mah_base = t, p.predicted_at(self.s)[1]    # 마지막 경로점 도착 또는 조종사 RTL·LAND
        if used is not None and self.t_up is not None:
            if self._t_last_wp is not None:
                # 마지막 경로점 이후 (RTL·착륙): 착륙 단계 예측을 시간으로 채운다
                pred_now = self._mah_base + min(t - self._t_last_wp, p.pred["landing_s"]) * F.X650_FIELD["rate_descent"]
            elif phase.startswith("경로") or phase.startswith("복귀"):
                _, pred_now = p.predicted_at(self.s)
            else:
                pred_now = p.mah_takeoff * min(1.0, (t - self.t_up) / max(p.pred["takeoff_s"], 0.1))
            if pred_now and pred_now > 1:
                ratio = used / pred_now
                remain_pred = max(p.total_mah - pred_now, 0.0)
                r_eff = max(ratio, 1.0) if (t - self.t_up) >= LIMITS["mah_warn_after_s"] else 1.0
                proj_total = used + remain_pred * r_eff
                if self.start_mah is not None:
                    proj_end = 100.0 * (self.start_mah - (proj_total - F.X650_FIELD["ground_mah"] / 2)) / p.capacity
                if (t - self.t_up) >= LIMITS["mah_warn_after_s"] and not self.done:
                    if ratio > 1 + F.X650_FIELD["err_p95"]:
                        self._alert(t, "mah", "warn", f"소모가 예측보다 {100 * (ratio - 1):.0f} % 많음 (상한 +{100 * F.X650_FIELD['err_p95']:.0f} %)")
                    else:
                        self._alert(t, "mah", None, "")
                if proj_end is not None and not self.done:
                    if proj_end < p.reserve_pct:
                        self._alert(t, "reserve", "alarm", f"예상 착륙 잔량 {proj_end:.1f} % < 예비 {p.reserve_pct:g} %")
                    else:
                        self._alert(t, "reserve", None, "")
        st.update(mah_pred_now=None if pred_now is None else round(pred_now, 1), mah_ratio=None if ratio is None else round(ratio, 3),
                  mah_proj_total=None if proj_total is None else round(proj_total, 1), end_pct_proj=None if proj_end is None else round(proj_end, 1))
        # GPS
        fx = smp.get("fix")
        if fx is not None and armed:
            self.fix_min = fx if self.fix_min is None else min(self.fix_min, fx)
            if fx < 3:
                self._alert(t, "gps", "alarm", f"GPS {FIX.get(fx, fx)}")
            elif fx < 6:
                self._alert(t, "gps", "warn", f"GPS {FIX.get(fx, fx)} (RTK Fixed 아님)")
            else:
                self._alert(t, "gps", None, "")
        la = smp.get("link_age")
        if la is not None and armed and not self.done:
            if la > LIMITS["link_timeout_s"]:
                self._alert(t, "link", "alarm", f"텔레메트리 끊김 {la:.1f} s – 기체 상태를 조종기로 확인")
            else:
                self._alert(t, "link", None, "")
        w = smp.get("wind")
        if w is not None and w.get("speed", 0) > F.X650_FIELD["valid"]["wind"]:
            self._alert(t, "wind", "warn", f"기체 추정 바람 {w['speed']:.1f} m/s")
        st["wind"] = w
        st["alerts"] = [dict(code=c, level=lv, msg=m) for c, (lv, m) in self.active.items()]
        st["events"] = self.events[-30:]
        if airborne or (armed and not self.track):
            if not self.track or math.dist(self.track[-1][:2], (smp["lat"] * 1e5, smp["lon"] * 1e5)) > 0.002:
                self.track.append((smp["lat"] * 1e5, smp["lon"] * 1e5))
        if used is not None and self.t_up is not None:
            mt = min((v["tip"] for v in clear.values()), default=None)
            self.series.append((round(t - self.t0, 1), round(self.s, 1), round(used, 1), None if pred_now is None else round(pred_now, 1),
                                None if mt is None else round(mt, 2)))
        if self.rec:
            mt = min((v["tip"] for v in clear.values()), default="")
            self._csv.write(",".join(str(v) for v in [round(t, 2), f"{smp['lat']:.8f}", f"{smp['lon']:.8f}", round(alt, 2), st["mah_used"], int(armed),
                                                        mode, fx, phase.split(" (")[0], st["xtrack"], mt, st["progress_m"], st["mah_pred_now"],
                                                        st["mah_ratio"], st["end_pct_proj"]]) + "\n")
        st["report"] = self.report
        self.last, self.state = dict(smp), st
        if self.done and self.rec:
            self.close()          # 착지 뒤에는 기록을 닫는다 (파일을 바로 열어 볼 수 있게)
        return st

    _t_last_wp = None

    # ---------------------------------------------------------------- 보고서
    def _make_report(self):
        p = self.p
        flight_s = (self.t_down - self.t_up) if (self.t_up and self.t_down) else None
        used = self.state.get("mah_used")
        pred = p.pred
        rows = []
        verdict = []
        if flight_s is not None:
            rows.append(["비행 시간 (이륙~착지)", f"{flight_s:.1f} s", f"{pred['airborne_s']:.1f} s", f"{100 * (flight_s / pred['airborne_s'] - 1):+.1f} %"])
        if used is not None:
            rows.append(["배터리 소모", f"{used:.0f} mAh", f"{pred['mah_total']:.0f} mAh (상한 {pred['mah_p95']:.0f})",
                         f"{100 * (used / pred['mah_total'] - 1):+.1f} %"])
            if used > pred["mah_p95"]:
                verdict.append(f"소모가 예측 상한(+{100 * F.X650_FIELD['err_p95']:.0f} %)을 넘었습니다 – 모델 재보정 필요")
            if self.start_mah is not None:
                end = 100 * (self.start_mah - used) / p.capacity
                rows.append(["착륙 잔량", f"{end:.1f} %", f"예비 {p.reserve_pct:g} % 이상", "지킴" if end >= p.reserve_pct else "미달"])
                if end < p.reserve_pct:
                    verdict.append(f"착륙 잔량 {end:.1f} % 가 예비 {p.reserve_pct:g} % 보다 적습니다")
        for z in p.zones:
            v = self.minclear[z.name]
            if math.isfinite(v):
                ok = v >= z.margin
                rows.append([f"금지구역 {z.name} 최소 이격 (기체 끝)", f"{v:.2f} m", f"여유 {z.margin:g} m 이상", "지킴" if ok else "침범"])
                if not ok:
                    verdict.append(f"금지구역 {z.name} 여유 {z.margin:g} m 를 지키지 못했습니다 (기체 끝 {v:.2f} m, 중심 {v + p.radius:.2f} m)")
        for z, h in p.over:
            v = self.minclear.get("↑" + z.name, math.inf)
            if math.isfinite(v):
                ok = v >= p.vmargin / 2
                rows.append([f"장애물 {z.name} 위 최소 높이 여유", f"{v:.1f} m", f"계획 {p.vmargin:g} m (최소 {p.vmargin / 2:g})", "지킴" if ok else "침범"])
                if not ok:
                    verdict.append(f"장애물 {z.name} (꼭대기 {h:g} m) 위를 {v:.1f} m 여유로 지났습니다")
        if self.xs:
            rows.append(["경로 이탈 (최대 / 평균)", f"{self.max_xtrack:.2f} / {sum(self.xs) / len(self.xs):.2f} m", f"{p.tracking:g} m 이하",
                         "지킴" if self.max_xtrack <= p.tracking else "초과"])
        if self.xs and self.max_xtrack > p.tracking:
            verdict.append(f"경로 이탈 최대 {self.max_xtrack:.2f} m 가 계획의 이탈 여유 {p.tracking:g} m 를 넘었습니다 – 바람·위치 제어 확인, "
                           f"다음 계획은 vehicle.tracking_error_m 을 {math.ceil(self.max_xtrack * 10) / 10:.1f} 로")
        if self.fix_min is not None and self.fix_min < 6:
            verdict.append(f"비행 중 GPS 가 {FIX.get(self.fix_min, self.fix_min)} 까지 떨어졌습니다 – 이격 판정 신뢰도 낮음")
        if self.fix_min is not None:
            rows.append(["GPS (비행 중 최저)", FIX.get(self.fix_min, str(self.fix_min)), "RTK Fixed", "지킴" if self.fix_min >= 6 else "확인"])
        n_alarm = sum(1 for e in self.events if e["level"] == "alarm")
        n_warn = sum(1 for e in self.events if e["level"] == "warn")
        rows.append(["경보 / 주의", f"{n_alarm} / {n_warn} 회", "0 / –", "지킴" if n_alarm == 0 else "확인"])
        if not verdict:
            verdict.append("계획 기준을 모두 지켰습니다")
        cal = None
        if used is not None and pred["mah_total"] > 0:
            cal = round(used / pred["mah_total"], 3)
        rep = dict(plan=p.name, rows=rows, header=["항목", "실측", "계획·기준", "판정"], verdict=verdict,
                   flight_s=flight_s, mah_used=used, mah_pred=round(pred["mah_total"], 1), mah_p95=round(pred["mah_p95"], 1),
                   min_clearance_tip={k: (round(v, 2) if math.isfinite(v) else None) for k, v in self.minclear.items()},
                   max_xtrack=round(self.max_xtrack, 2), alarms=n_alarm, warnings=n_warn, model_ratio=cal,
                   note=("model_ratio = 실측 소모 / 예측. 같은 조건 비행이 여러 번 쌓이면 field.X650_FIELD 소모율 재보정에 씀 "
                         "(scripts/fit_field_x650.py 에 이번 BIN 로그를 더해 다시 맞춘다)"),
                   events=self.events, series=self.series)
        if self.rec:
            (self.rec / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
            self._csv.flush()
        return rep

    def finish(self):
        """입력이 끝났는데 시동이 꺼지지 않은 경우(로그 끝 등)에도 보고서를 만든다."""
        if not self.done and self.t0 is not None:
            self.t_down = self.last["t"] if self.last else None
            self.done = True
            self.report = self._make_report()
        self.close()
        return self.report

    def close(self):
        if self.rec:
            for f in (self._csv, self._ev):
                try:
                    f.flush(); f.close()
                except Exception:  # noqa
                    pass
            self.rec = None


# =============================================================================== 기체 연결 (pymavlink)
class Link:
    """기체 연결. url 예: 'COM5' (텔레메트리, baud 57600), 'udpin:0.0.0.0:14550' (지상국 전달), 'tcp:127.0.0.1:5760' (SITL).

    한 스레드가 모든 메시지를 읽어 상태를 갱신하고, 미션·매개변수 주고받기는 대기열로 그 메시지를 받는다."""

    def __init__(self, url, baud=57600, sysid=SYSID_GCS, timeout=3.0):
        from pymavlink import mavutil
        self.mavutil = mavutil
        self.mv = mavutil.mavlink
        self.url, self.timeout = url, timeout
        kw = dict(source_system=sysid, dialect="ardupilotmega", autoreconnect=True)
        if not url.startswith(("udp", "tcp")):
            kw["baud"] = int(baud)
        self.m = mavutil.mavlink_connection(url, **kw)
        self.st = dict(t_rx=None)
        self.statustext = []
        self.waiters = []
        self.lock = threading.Lock()
        self._run = False
        self._th = None
        self.target = None
        self.home = None
        self.params = {}

    # ---------------------------------------------------------------- 읽기
    def start(self):
        self._run = True
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()
        return self

    def _loop(self):
        t_hb = 0.0
        while self._run:
            now = time.time()
            if now - t_hb > 1.0:
                t_hb = now
                try:
                    self.m.mav.heartbeat_send(self.mv.MAV_TYPE_GCS, self.mv.MAV_AUTOPILOT_INVALID, 0, 0, 0)
                except Exception:  # noqa
                    pass
            try:
                msg = self.m.recv_match(blocking=True, timeout=0.1)
            except Exception:  # noqa – 직렬 포트 순간 끊김 등
                time.sleep(0.1)
                continue
            if msg is None or msg.get_type() == "BAD_DATA":
                continue
            if msg.get_srcSystem() == self.m.source_system:
                continue
            self._handle(msg)
            with self.lock:
                for types, q in list(self.waiters):
                    if msg.get_type() in types:
                        q.put(msg)

    def _handle(self, msg):
        t, s = msg.get_type(), self.st
        if t == "HEARTBEAT":
            if msg.autopilot == self.mv.MAV_AUTOPILOT_INVALID or msg.type == self.mv.MAV_TYPE_GCS:
                return
            if self.target is None:
                self.target = (msg.get_srcSystem(), msg.get_srcComponent())
                self.m.target_system, self.m.target_component = self.target
                self._request_streams()
            s.update(armed=bool(msg.base_mode & self.mv.MAV_MODE_FLAG_SAFETY_ARMED), mode=COPTER_MODES.get(msg.custom_mode, str(msg.custom_mode)),
                     t_hb=time.time(), vtype=msg.type, autopilot=msg.autopilot)
        elif t == "GLOBAL_POSITION_INT":
            s.update(lat=msg.lat / 1e7, lon=msg.lon / 1e7, alt=msg.relative_alt / 1000.0, t_rx=time.time(), t_fc=msg.time_boot_ms / 1000.0)
        elif t == "GPS_RAW_INT":
            hacc = getattr(msg, "h_acc", 0)            # MAVLink2 확장 [mm], 0 이면 모름
            s.update(fix=msg.fix_type, sats=msg.satellites_visible, eph=msg.eph,
                     h_acc=hacc / 1000.0 if hacc and hacc < 4_000_000_000 else None, alt_msl=msg.alt / 1000.0)
        elif t == "BATTERY_STATUS" and msg.id == 0:
            s.update(mah=float(msg.current_consumed) if msg.current_consumed >= 0 else None,
                     remaining_pct=float(msg.battery_remaining) if msg.battery_remaining >= 0 else None,
                     curr=msg.current_battery / 100.0 if msg.current_battery >= 0 else None,
                     batt_temp=msg.temperature / 100.0 if msg.temperature != 32767 else None)
            v0 = msg.voltages[0]
            if s.get("volt") is None and 0 < v0 < 65535:   # SYS_STATUS 가 없을 때 대비 (셀 감시가 없으면 [0] 은 전체 전압)
                s["volt"] = v0 / 1000.0
        elif t == "SYS_STATUS":
            if msg.voltage_battery not in (0, 65535):
                s.update(volt=msg.voltage_battery / 1000.0)
            pre = 0x10000000                               # MAV_SYS_STATUS_PREARM_CHECK
            if msg.onboard_control_sensors_enabled & pre:
                s.update(prearm_ok=bool(msg.onboard_control_sensors_health & pre))
            s.update(load=msg.load / 10.0)
        elif t == "VFR_HUD":
            s.update(gs=msg.groundspeed, heading=msg.heading, climb=msg.climb, throttle=msg.throttle)
        elif t == "EKF_STATUS_REPORT":
            # 자세·수평 속도·수평 위치(절대) 가 모두 좋아야 위치 비행 가능
            need = 0x01 | 0x02 | 0x10
            s.update(ekf_ok=(msg.flags & need) == need and not (msg.flags & 0x400), ekf_flags=msg.flags,
                     ekf_var=round(max(msg.velocity_variance, msg.pos_horiz_variance, msg.compass_variance), 2))
        elif t == "RADIO_STATUS":                          # SiK 무선 모뎀이 보냄 (rssi 0–254)
            s.update(rssi=msg.rssi, remrssi=msg.remrssi, noise=msg.noise, remnoise=msg.remnoise, rxerrors=msg.rxerrors,
                     t_radio=time.time())
        elif t == "MISSION_CURRENT":
            s.update(seq=msg.seq)
        elif t == "HOME_POSITION":
            self.home = (msg.latitude / 1e7, msg.longitude / 1e7)
        elif t == "WIND":
            s.update(wind=dict(dir=msg.direction, speed=msg.speed))
        elif t == "STATUSTEXT":
            self.statustext.append((time.time(), msg.text))
            self.statustext = self.statustext[-50:]

    def _request_streams(self):
        try:
            self.m.mav.request_data_stream_send(self.m.target_system, self.m.target_component, self.mv.MAV_DATA_STREAM_ALL, 5, 1)
            # 위치·GPS·배터리·SYS·미션 현재·홈·VFR_HUD·EKF
            for mid, hz in ((33, 10), (24, 2), (147, 2), (1, 2), (42, 2), (242, 0.2), (74, 2), (193, 1)):
                self.m.mav.command_long_send(self.m.target_system, self.m.target_component, 511, 0, mid, 1e6 / hz, 0, 0, 0, 0, 0)
        except Exception:  # noqa
            pass

    def _wait(self, types, timeout):
        q = queue.Queue()
        ent = (set(types), q)
        with self.lock:
            self.waiters.append(ent)
        return ent

    def _unwait(self, ent):
        with self.lock:
            if ent in self.waiters:
                self.waiters.remove(ent)

    def record(self, path):
        """받은 MAVLink 를 그대로 .tlog 로 남긴다 (Mission Planner · QGC 에서 다시 볼 수 있음)."""
        try:
            self.m.setup_logfile(str(path), mode="wb")
            return True
        except Exception:  # noqa
            return False

    def connect(self, timeout=10.0):
        if not self._run:
            self.start()
        t_end = time.time() + timeout
        while time.time() < t_end:
            if self.target is not None:
                return True
            time.sleep(0.1)
        return False

    def sample(self):
        s = dict(self.st)
        s["t"] = s.get("t_fc", time.time())      # 기체 시계 (무선 지연·배속 리허설에 흔들리지 않게)
        s["link_age"] = None if s.get("t_rx") is None else time.time() - s["t_rx"]
        return s

    # ---------------------------------------------------------------- 매개변수 (읽기만)
    def read_params(self, names, timeout=None):
        ent = self._wait(["PARAM_VALUE"], timeout)
        try:
            for n in names:
                self.m.mav.param_request_read_send(self.m.target_system, self.m.target_component, n.encode(), -1)
            t_end = time.time() + (timeout or self.timeout)
            want = set(names)
            while want and time.time() < t_end:
                try:
                    msg = ent[1].get(timeout=0.2)
                except queue.Empty:
                    continue
                pid = msg.param_id if isinstance(msg.param_id, str) else msg.param_id.decode()
                pid = pid.rstrip("\x00")
                self.params[pid] = msg.param_value
                want.discard(pid)
            return {n: self.params.get(n) for n in names}
        finally:
            self._unwait(ent)

    # ---------------------------------------------------------------- 미션 주고받기
    def upload(self, items, mission_type=MT_MISSION):
        mv = self.mv
        ent = self._wait(["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], None)
        try:
            self.m.mav.mission_count_send(self.m.target_system, self.m.target_component, len(items), mission_type)
            t_end = time.time() + self.timeout + 0.5 * len(items)
            while time.time() < t_end:
                try:
                    msg = ent[1].get(timeout=0.3)
                except queue.Empty:
                    continue
                if getattr(msg, "mission_type", 0) != mission_type:
                    continue
                if msg.get_type() == "MISSION_ACK":
                    return msg.type == mv.MAV_MISSION_ACCEPTED, f"응답 {msg.type}"
                it = items[msg.seq]
                p = it["p"]
                self.m.mav.mission_item_int_send(self.m.target_system, self.m.target_component, msg.seq, it["frame"], it["cmd"],
                                                 1 if (msg.seq == 0 and mission_type == MT_MISSION) else 0, 1,
                                                 float(p[0]), float(p[1]), float(p[2]), float(p[3]),
                                                 int(round(it["lat"] * 1e7)), int(round(it["lon"] * 1e7)), float(it["alt"]), mission_type)
            return False, "시간 초과"
        finally:
            self._unwait(ent)

    def download(self, mission_type=MT_MISSION):
        mv = self.mv
        ent = self._wait(["MISSION_COUNT", "MISSION_ITEM_INT"], None)
        try:
            self.m.mav.mission_request_list_send(self.m.target_system, self.m.target_component, mission_type)
            n, items, t_end = None, {}, time.time() + self.timeout
            while time.time() < t_end:
                try:
                    msg = ent[1].get(timeout=0.3)
                except queue.Empty:
                    if n is not None and len(items) < n:      # 다시 요청
                        self.m.mav.mission_request_int_send(self.m.target_system, self.m.target_component, len(items), mission_type)
                    continue
                if getattr(msg, "mission_type", 0) != mission_type:
                    continue
                if msg.get_type() == "MISSION_COUNT":
                    n = msg.count
                    if n == 0:
                        break
                    self.m.mav.mission_request_int_send(self.m.target_system, self.m.target_component, 0, mission_type)
                    t_end = time.time() + self.timeout + 0.5 * n
                elif n is not None:
                    items[msg.seq] = dict(frame=msg.frame, cmd=msg.command, p=[msg.param1, msg.param2, msg.param3, msg.param4],
                                          lat=msg.x / 1e7, lon=msg.y / 1e7, alt=msg.z)
                    if len(items) >= n:
                        break
                    self.m.mav.mission_request_int_send(self.m.target_system, self.m.target_component, len(items), mission_type)
            self.m.mav.mission_ack_send(self.m.target_system, self.m.target_component, mv.MAV_MISSION_ACCEPTED, mission_type)
            if n is None:
                return None
            return [items[k] for k in sorted(items)] if len(items) == n else None
        finally:
            self._unwait(ent)

    def close(self):
        self._run = False
        if self._th:
            self._th.join(timeout=1.0)
        for f in (getattr(self.m, "logfile", None),):
            try:
                if f:
                    f.flush(); f.close()
            except Exception:  # noqa
                pass
        try:
            self.m.close()
        except Exception:  # noqa
            pass


AUTO_BAUDS = (57600, 115200)     # SiK 무선 모뎀 기본 57600, USB 직결(SERIAL0) 115200
VEHICLE_PARAMS = ["BATT_CAPACITY", "BATT_MONITOR", "FRAME_CLASS", "FRAME_TYPE", "SYSID_THISMAV"]


def vehicle_view(link, capacity=None):
    """화면에 보일 기체 데이터 묶음 (계획 없이도). 숫자가 없으면 None."""
    s = link.sample()
    age = s.get("link_age")
    hb = s.get("t_hb")
    cap = capacity or link.params.get("BATT_CAPACITY") or None
    b = battery_state(s, cap) if cap else None
    r = lambda v, d=2: None if v is None else round(v, d)  # noqa: E731
    radio = None
    if s.get("t_radio") and time.time() - s["t_radio"] < 5:
        radio = dict(rssi=s.get("rssi"), remrssi=s.get("remrssi"), noise=s.get("noise"), remnoise=s.get("remnoise"),
                     rxerrors=s.get("rxerrors"))
    return dict(
        sysid=None if link.target is None else link.target[0], url=link.url, baud=getattr(link, "baud", None),
        hb_age=None if hb is None else round(time.time() - hb, 1), pos_age=r(age, 1),
        armed=s.get("armed"), mode=s.get("mode"), prearm_ok=s.get("prearm_ok"), ekf_ok=s.get("ekf_ok"), ekf_var=s.get("ekf_var"),
        lat=s.get("lat"), lon=s.get("lon"), alt=r(s.get("alt")), alt_msl=r(s.get("alt_msl")), home=list(link.home) if link.home else None,
        fix=s.get("fix"), fix_name=FIX.get(s.get("fix"), s.get("fix")), sats=s.get("sats"),
        hdop=None if s.get("eph") in (None, 65535) else round(s["eph"] / 100.0, 2), h_acc=r(s.get("h_acc"), 3),
        gs=r(s.get("gs")), heading=s.get("heading"), climb=r(s.get("climb")), throttle=s.get("throttle"),
        volt=r(s.get("volt")), curr=r(s.get("curr")), mah=r(s.get("mah"), 0), fc_pct=s.get("remaining_pct"), batt_temp=s.get("batt_temp"),
        battery=b, capacity=cap, params={k: link.params[k] for k in VEHICLE_PARAMS if k in link.params},
        wind=s.get("wind"), radio=radio, statustext=[t for _, t in link.statustext[-8:]])


def fence_items(fence):
    """[(inclusion, [(lat, lon)…])] → MAVLink 지오펜스 항목 (ArduCopter 4.x 다각형 펜스)."""
    out = []
    for inc, poly in fence:
        for lat, lon in poly:
            out.append(dict(frame=0, cmd=FENCE_INCL if inc else FENCE_EXCL, p=[len(poly), 0, 0, 0], lat=lat, lon=lon, alt=0.0))
    return out


def compare_mission(planned, got, tol_m=0.05):
    """계획 항목과 기체에서 내려받은 항목을 한 줄씩 대조. 반환: (일치 여부, 차이 목록)."""
    if got is None:
        return False, ["기체에서 미션을 받지 못했습니다"]
    diffs = []
    if len(planned) != len(got):
        diffs.append(f"항목 수 {len(got)} (계획 {len(planned)})")
    for i, (a, b) in enumerate(zip(planned, got)):
        if a["cmd"] != b["cmd"]:
            diffs.append(f"{i}번 명령 {b['cmd']} (계획 {a['cmd']})")
            continue
        if i == 0:
            continue                      # 0번은 홈: ArduCopter 가 실제 홈으로 바꿔 돌려준다
        if a["cmd"] in (16, 21) and (a["lat"] or a["lon"]):
            d = math.dist(F.Frame(a["lat"], a["lon"]).xy(b["lat"], b["lon"]), (0, 0))
            if d > tol_m:
                diffs.append(f"{i}번 위치 {d:.2f} m 다름")
        if a["cmd"] in (16, 22) and abs(a["alt"] - b["alt"]) > 0.05:      # 이륙은 고도만 (위치는 기체가 쓰지 않음)
            diffs.append(f"{i}번 고도 {b['alt']:.2f} m (계획 {a['alt']:.2f})")
        if a["cmd"] in (16, 22, 21) and a["frame"] != b["frame"] and not (a["frame"] in (3, 6) and b["frame"] in (3, 6)):
            diffs.append(f"{i}번 고도 기준 {b['frame']} (계획 {a['frame']})")
        if a["cmd"] == 178 and abs(a["p"][1] - b["p"][1]) > 0.01:
            diffs.append(f"{i}번 속도 {b['p'][1]:.2f} m/s (계획 {a['p'][1]:.2f})")
    return not diffs, diffs


# =============================================================================== 배터리 초기 상태
# LiPo 셀 휴지 전압 → 잔량 % (일반 표). 11/27 시동 직전 11회 (0.4–0.5 A, 비행 사이 몇 분 쉼) 에 대면
# 기체 표시보다 2.2–4.5 %p 낮게 나옴 (평균 3.1) – 충분히 쉬지 않은 전압이라 낮은 쪽, 즉 안전한 쪽으로 틀림.
LIPO_OCV = [(3.27, 0), (3.61, 5), (3.69, 10), (3.71, 15), (3.73, 20), (3.75, 25), (3.77, 30), (3.79, 35), (3.80, 40), (3.82, 45),
            (3.84, 50), (3.85, 55), (3.87, 60), (3.91, 65), (3.95, 70), (3.98, 75), (4.02, 80), (4.08, 85), (4.11, 90), (4.15, 95), (4.20, 100)]
BATT_LIMITS = dict(rest_curr_a=2.0,      # 이보다 작은 전류에서만 휴지 전압으로 봄 (11/27 대기 0.4–0.5 A)
                   agree_pct=10.0,       # 기체 표시와 전압 추정이 이 안이면 기체 표시를 씀 (11/27 최대 4.5 %p 차)
                   cell_v=(3.0, 4.35))   # 셀 전압이 이 밖이면 셀 수 설정이 틀린 것으로 봄


def ocv_pct(cell_v):
    """셀 휴지 전압 [V] → 잔량 % (LIPO_OCV 선형 보간)."""
    if cell_v <= LIPO_OCV[0][0]:
        return 0.0
    for (v0, p0), (v1, p1) in zip(LIPO_OCV, LIPO_OCV[1:]):
        if cell_v <= v1:
            return p0 + (p1 - p0) * (cell_v - v0) / (v1 - v0)
    return 100.0


def battery_state(s, capacity, cells=6):
    """시동 전 기체 배터리의 초기 잔량을 정한다.

    ArduCopter 의 잔량 % 는 전원을 켤 때 배터리가 가득 찼다고 보고 그 뒤 소모 mAh 를 빼서 낸다 (11/27: BATT_MONITOR=21,
    잔량 = 100 − 누적 소모/10000). 덜 충전된 배터리를 꽂아도 100 % 로 나오므로, 시동 전 휴지 전압으로 따로 추정해 대조한다.
    둘이 BATT_LIMITS['agree_pct'] 안이면 기체 표시(전류 적산이라 더 촘촘함), 어긋나면 낮은 쪽을 쓴다.
    반환 dict: pct(계획에 쓸 잔량 %), mah, source, level('ok'|'warn'|'fail'), note, fc_pct, ocv_pct, volt, cell_v, curr, used_mah"""
    fc, v, i = s.get("remaining_pct"), s.get("volt"), s.get("curr")
    out = dict(fc_pct=fc, volt=v, curr=i, used_mah=s.get("mah"), cells=cells, cell_v=None, ocv_pct=None, pct=None, mah=None,
               source=None, level="ok", note="")
    lo, hi = BATT_LIMITS["cell_v"]
    if v:
        out["cell_v"] = round(v / cells, 3)
        if not lo <= v / cells <= hi:
            out.update(level="warn", note=f"셀당 {v / cells:.2f} V – {cells}셀이 맞는지 확인 (전압 추정 안 함)")
        elif s.get("armed") or (i is not None and abs(i) >= BATT_LIMITS["rest_curr_a"]):
            out["note"] = "시동 중이거나 전류가 커서 전압으로 추정하지 않음"
        else:
            out["ocv_pct"] = round(ocv_pct(v / cells), 1)
    o = out["ocv_pct"]
    if fc is not None and o is not None:
        if abs(fc - o) <= BATT_LIMITS["agree_pct"]:
            out.update(pct=fc, source="기체 표시 (전압 추정과 맞음)")
        else:
            out.update(pct=min(fc, o), level="warn",
                       source="전압 추정" if o < fc else "기체 표시",
                       note=(f"기체 표시 {fc:.0f} % 와 전압 추정 {o:.0f} % 가 {abs(fc - o):.0f} %p 다름 – "
                             + ("덜 충전된 배터리를 꽂았거나 배터리를 바꾼 뒤 FC 를 다시 켜지 않았을 수 있음 "
                                "(FC 의 mAh 기준 저용량 보호도 틀린 잔량으로 동작). " if o < fc else "")
                             + "낮은 쪽으로 계획"))
    elif o is not None:
        out.update(pct=o, source="전압 추정 (기체 잔량 정보 없음)", level="warn")
    elif fc is not None:
        out.update(pct=fc, source="기체 표시 (전압으로 확인 못 함)", level="warn" if not out["note"] else out["level"])
    else:
        out.update(level="fail", note="배터리 전압·잔량 정보 없음")
    if out["pct"] is not None:
        out["pct"] = round(float(out["pct"]), 1)
        out["mah"] = round(capacity * out["pct"] / 100.0, 0)
    return out


def _pct_to_cell_v(pct):
    """잔량 % → 셀 휴지 전압 (LIPO_OCV 의 역). 모의 기체용."""
    pct = min(max(pct, 0.0), 100.0)
    for (v0, p0), (v1, p1) in zip(LIPO_OCV, LIPO_OCV[1:]):
        if pct <= p1:
            return v0 + (v1 - v0) * (pct - p0) / (p1 - p0)
    return LIPO_OCV[-1][0]


def battery_verdict(b, plan):
    """기체에서 정한 초기 잔량으로 이 계획의 착륙 잔량을 다시 판정. (항목, 판정, 내용) 반환."""
    if b["pct"] is None:
        return ("배터리", "fail", b["note"])
    end95 = b["pct"] - 100.0 * plan.pred["mah_p95"] / plan.capacity
    lvl = "ok" if end95 >= plan.reserve_pct else "fail"
    if lvl == "ok" and b["level"] == "warn":
        lvl = "warn"
    msg = (f"초기 {b['pct']:.0f} % ({b['source']}) → 착륙 {end95:.1f} % (상한 소모 {plan.pred['mah_p95']:.0f} mAh), 예비 {plan.reserve_pct:.0f} % "
           + ("이상 – 가능" if end95 >= plan.reserve_pct else "미만 – 불가"))
    parts = [f"{b['volt']:.2f} V" if b.get("volt") else None, f"셀당 {b['cell_v']:.2f} V" if b.get("cell_v") else None,
             f"기체 표시 {b['fc_pct']:.0f} %" if b.get("fc_pct") is not None else None,
             f"전압 추정 {b['ocv_pct']:.0f} %" if b.get("ocv_pct") is not None else None]
    msg += " · " + ", ".join(p for p in parts if p)
    if b["note"]:
        msg += " · " + b["note"]
    if plan.start_mah is not None:
        pin = 100.0 * plan.start_mah / plan.capacity
        if abs(pin - b["pct"]) > 5:
            msg += f" · 계획 입력은 {pin:.0f} % – 기체 값으로 다시 계획하세요"
            if lvl == "ok":
                lvl = "warn"
    return ("배터리", lvl, msg)


# =============================================================================== 비행 전 점검
PARAMS = ["FENCE_ENABLE", "FENCE_TYPE", "FENCE_ACTION", "BATT_LOW_MAH", "BATT_CRT_MAH", "BATT_CAPACITY", "BATT_FS_LOW_ACT",
          "WP_RADIUS_M", "WPNAV_RADIUS", "ANGLE_MAX", "RTL_CONE_SLOPE"]


def preflight(link: Link, plan: FlightPlan, battery=None):
    """반환: [(항목, 판정 'ok'|'warn'|'fail', 내용)]. 매개변수는 읽기만 한다.
    battery: battery_state() 결과 (없으면 여기서 구함)."""
    out = []
    s = link.sample()
    if link.target is None:
        return [("연결", "fail", "기체 HEARTBEAT 없음")]
    out.append(("연결", "ok", f"시스템 {link.target[0]}, 모드 {s.get('mode')}, {'시동 걸림' if s.get('armed') else '시동 꺼짐'}"))
    if s.get("armed"):
        out.append(("시동 상태", "warn", "이미 시동이 걸려 있습니다 – 미션 올리기는 시동 전에"))
    fx = s.get("fix")
    if fx is None:
        out.append(("GPS", "fail", "GPS 정보 없음"))
    else:
        out.append(("GPS", "ok" if fx >= 6 else ("warn" if fx >= 3 else "fail"), f"{FIX.get(fx, fx)}, 위성 {s.get('sats')}개"))
    if s.get("lat") is not None:
        d = math.hypot(*plan.frame.xy(s["lat"], s["lon"]))
        lvl = "ok" if d <= 2.0 else ("warn" if d <= 5.0 else "fail")
        out.append(("출발점", lvl, f"기체 위치와 계획 출발점 거리 {d:.2f} m" + ("" if lvl == "ok" else " – 기체를 출발점에 두거나 출발점을 고쳐 다시 계획")))
    else:
        out.append(("출발점", "fail", "기체 위치 없음"))
    out.append(battery_verdict(battery or battery_state(s, plan.capacity), plan))
    P = link.read_params(PARAMS)
    fe = P.get("FENCE_ENABLE")
    out.append(("FENCE_ENABLE", "ok" if fe == 1 else "warn", "1 – 지오펜스 켜짐" if fe == 1 else f"{fe if fe is None else int(fe)} – 지오펜스 꺼짐 (권장 1)"))
    ft = P.get("FENCE_TYPE")
    if ft is not None:
        out.append(("FENCE_TYPE", "ok" if int(ft) & 4 else "warn", f"{int(ft)} – 다각형(4) {'포함' if int(ft) & 4 else '빠짐'}"))
    fa = P.get("FENCE_ACTION")
    if fa is not None:
        out.append(("FENCE_ACTION", "warn" if int(fa) in (1, 6) else "ok",
                    f"{int(fa)}" + (" – RTL 은 금지구역을 가로질러 돌아올 수 있음. 현장 협의 (예: 4 Brake)" if int(fa) in (1, 6) else "")))
    for n in ("BATT_LOW_MAH", "BATT_CRT_MAH"):
        v = P.get(n)
        if v is not None:
            out.append((n, "ok" if v > 0 else "warn", f"{v:.0f}" + ("" if v > 0 else " – 저용량 보호 없음")))
    cap = P.get("BATT_CAPACITY")
    if cap is not None and abs(cap - plan.capacity) > 1:
        out.append(("BATT_CAPACITY", "warn", f"{cap:.0f} mAh (계획 {plan.capacity:.0f})"))
    wr = P.get("WP_RADIUS_M")
    if wr is None and P.get("WPNAV_RADIUS") is not None:
        wr = P["WPNAV_RADIUS"] / 100.0
    if wr is not None and plan.legs:
        short = min(L for L in plan.legs if L > 0.01) if any(L > 0.01 for L in plan.legs) else 0
        out.append(("경로점 반경", "warn" if short and wr > short / 2 else "ok", f"{wr:.2f} m (가장 짧은 구간 {short:.1f} m)"))
    return out


# =============================================================================== 로그 재생
def read_bin(path):
    """ArduCopter .BIN → (표본 목록, 미션 항목). 표본은 Monitor.update 형식."""
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(str(path))
    pos, bat, gps, modes, arm, cmds = [], [], [], [], [], {}
    while True:
        g = m.recv_match(type=["POS", "BAT", "GPS", "MODE", "ARM", "EV", "CMD"])
        if g is None:
            break
        t = g.get_type()
        ts = g.TimeUS * 1e-6 if hasattr(g, "TimeUS") else None
        if t == "POS":
            pos.append((ts, g.Lat, g.Lng, g.RelHomeAlt))
        elif t == "BAT" and getattr(g, "Inst", 0) == 0:
            bat.append((ts, g.CurrTot, g.Volt, g.Curr, getattr(g, "RemPct", None)))
        elif t == "GPS" and getattr(g, "I", 0) == 0:
            gps.append((ts, g.Status))
        elif t == "MODE":
            modes.append((ts, COPTER_MODES.get(g.ModeNum if hasattr(g, "ModeNum") else g.Mode, str(g.Mode))))
        elif t == "ARM":
            arm.append((ts, bool(g.ArmState)))
        elif t == "EV" and g.Id in (10, 11):          # 10 시동, 11 끔 (ARM 기록이 없는 펌웨어 대비)
            arm.append((ts, g.Id == 10))
        elif t == "CMD":
            cmds[g.CNum] = (g.CNum, g.CId, g.Lat, g.Lng, g.Alt, g.Prm2)
    try:
        m.close()                 # 파일을 놓아 준다 (Windows 에서 열린 채면 지우거나 옮길 수 없음)
    except Exception:  # noqa
        pass
    arm.sort()
    # LOG_DISARMED=0 이면 로그가 시동 직후부터 시작해 '시동' 기록이 없다 → 첫 기록이 '끔' 이면 처음부터 시동으로 본다
    if pos and arm and not arm[0][1]:
        arm.insert(0, (pos[0][0] - 1e-3, True))
    elif pos and not arm and any(p[3] > 1.0 for p in pos):
        arm.append((pos[0][0] - 1e-3, True))
    out = []
    ib = ig = im = ia = 0
    armed, mode, fix = False, None, None
    b = None
    for ts, lat, lon, alt in pos:
        while ib < len(bat) and bat[ib][0] <= ts:
            b = bat[ib]; ib += 1
        while ig < len(gps) and gps[ig][0] <= ts:
            fix = gps[ig][1]; ig += 1
        while im < len(modes) and modes[im][0] <= ts:
            mode = modes[im][1]; im += 1
        while ia < len(arm) and arm[ia][0] <= ts:
            armed = arm[ia][1]; ia += 1
        out.append(dict(t=ts, lat=lat, lon=lon, alt=alt, armed=armed, mode=mode, fix=fix,
                        mah=None if b is None else b[1], volt=None if b is None else b[2], curr=None if b is None else b[3],
                        remaining_pct=None if b is None else b[4]))
    return out, [cmds[k] for k in sorted(cmds)]


class Replay:
    """로그 표본을 시간에 맞춰 내준다 (speed 배속). Link 와 같은 sample() 을 가진다."""

    def __init__(self, samples, speed=5.0):
        self.samples, self.speed = samples, float(speed)
        self.i, self.t_wall0 = 0, None
        self.target = ("log", 0)
        self.done = False

    def sample(self):
        if self.t_wall0 is None:
            self.t_wall0 = time.time()
        if self.speed <= 0:
            self.i = len(self.samples) - 1
        else:
            t_log = self.samples[0]["t"] + (time.time() - self.t_wall0) * self.speed
            while self.i < len(self.samples) - 1 and self.samples[self.i + 1]["t"] <= t_log:
                self.i += 1
        if self.i >= len(self.samples) - 1:
            self.done = True
        return dict(self.samples[self.i])

    def pending(self):
        """지난 호출 이후의 표본을 모두 (분석에서 빠뜨리지 않게)."""
        if self.t_wall0 is None:
            self.t_wall0 = time.time()
        t_log = self.samples[0]["t"] + (time.time() - self.t_wall0) * self.speed if self.speed > 0 else math.inf
        out = []
        while self.i < len(self.samples) and self.samples[self.i]["t"] <= t_log:
            out.append(self.samples[self.i]); self.i += 1
        if self.i >= len(self.samples):
            self.done = True
        return out

    def close(self):
        pass


# =============================================================================== 모의 기체 (리허설)
class FieldSim:
    """현장 모드 리허설용 모의 기체: MAVLink 로 미션·지오펜스 받기/내주기, 매개변수 응답, AUTO 비행(가감속·RTL·착륙),
    11/27 소모율로 배터리, 경로 이탈 흔들림. ArduPilot 이 아니다 – 절차·화면·분석을 기체 없이 확인하는 용도.

    faults: dict(push=(북, 동) m/s 바람에 밀리는 속도, drain=1.0 소모 배율, gps_drop_at=초, lateral=0.25 흔들림 m,
                 fc_full=True 면 기체 표시 잔량이 100 % 에서 시작 (덜 충전된 배터리를 꽂은 경우), start_pct=실제 잔량 %)"""

    PARAMS = dict(FENCE_ENABLE=0, FENCE_TYPE=7, FENCE_ACTION=1, BATT_LOW_MAH=0, BATT_CRT_MAH=0, BATT_CAPACITY=10000, BATT_FS_LOW_ACT=0,
                  WP_RADIUS_M=2.0, ANGLE_MAX=3000, RTL_CONE_SLOPE=3.0, BATT_MONITOR=21, FRAME_CLASS=1, FRAME_TYPE=1, SYSID_THISMAV=1)   # 11/27 로그와 같은 안전 설정 (꺼짐)

    def __init__(self, url="tcpin:127.0.0.1:14660", home=(35.0204137, 128.3891060), rate=1.0, faults=None, start_pct=95.0):
        from pymavlink import mavutil
        self.m = mavutil.mavlink_connection(url, source_system=1, dialect="ardupilotmega")
        self.mv = mavutil.mavlink
        self.rate = float(rate)
        self.f = dict(push=(0.0, 0.0), drain=1.0, gps_drop_at=None, lateral=0.25)
        self.f.update(faults or {})
        if self.f.get("start_pct") is not None:
            start_pct = float(self.f["start_pct"])
        self.params = dict(self.PARAMS)
        self.mission, self.fence = [], []
        self._rx = None
        self.lat, self.lon = home
        self.home = home
        self.alt = 0.0
        self.v = 0.0
        self._hdg = 0.0
        self.armed = False
        self.mode = 0
        self.seq = 0
        self.mah = 0.0
        self.cap = 10000.0
        self.start_pct = start_pct
        self.t = 0.0
        self.hold = 0.0
        self.phase = None
        self._run = False

    def start(self):
        self._run = True
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()
        return self

    def stop(self):
        self._run = False
        self._th.join(timeout=2.0)
        self.m.close()

    def start_auto(self):
        """조종사가 시동 → AUTO 로 바꾼 것 (리허설에서만)."""
        if len(self.mission) < 3:
            raise RuntimeError("미션이 없습니다")
        self.armed, self.mode, self.seq, self.v = True, 3, 1, 0.0
        self.mah += 5.0

    # ---------------------------------------------------------------- 운동
    def _xy(self):
        return F.Frame(*self.home).xy(self.lat, self.lon)

    def _set_xy(self, x, y):
        self.lat, self.lon = F.Frame(*self.home).ll(x, y)

    def _advance(self, dt):
        M = F.X650_FIELD
        self.t += dt
        if not self.armed:
            return
        rate = M["rate_cruise"]
        if self.mode == 3 and self.seq < len(self.mission):
            it = self.mission[self.seq]
            c = it["cmd"]
            if c == 22:                                     # 이륙
                rate = M["rate_takeoff"]
                self.alt = min(it["alt"], self.alt + 2.5 * dt)
                if self.alt >= it["alt"] - 1e-6:
                    self.seq += 1
            elif c == 178:
                self.speed = it["p"][1] if it["p"][1] > 0 else getattr(self, "speed", 5.0)
                self.seq += 1
            elif c == 16:
                self._goto(F.Frame(*self.home).xy(it["lat"], it["lon"]), it["alt"], dt)
            elif c == 20:
                self.mode, self.phase = 6, None
            elif c == 21:
                self.mode = 9
            else:
                self.seq += 1
        elif self.mode == 6:                                # RTL: 홈으로 → 5 s 대기 → 하강
            x, y = self._xy()
            if math.hypot(x, y) > 0.3 and self.phase is None:
                self._goto((0.0, 0.0), self.alt, dt, advance=False)
            else:
                if self.phase is None:
                    self.phase, self.hold = "loiter", 5.0
                if self.phase == "loiter":
                    self.hold -= dt
                    if self.hold <= 0:
                        self.phase = "descend"
                else:
                    rate = M["rate_descent"]
                    self._descend(dt)
        elif self.mode == 9:
            rate = M["rate_descent"]
            self._descend(dt)
        self.mah += rate * dt * self.f["drain"] * (1 + 0.02 * math.sin(self.t * 0.7))

    def _descend(self, dt):
        M = F.X650_FIELD
        vz = M["spd_dn"] if self.alt > M["land_alt_low"] else M["land_spd"]
        self.alt = max(0.0, self.alt - vz * dt)
        if self.alt <= 0.0:
            self.ground = getattr(self, "ground", 0.0) + dt      # 착지 판정·모터 정지까지 (ArduCopter 약 4 s)
            if self.ground >= 4.0:
                self.armed, self.mode, self.ground = False, 0, 0.0

    def _goto(self, tgt, alt, dt, advance=True):
        x, y = self._xy()
        d = math.hypot(tgt[0] - x, tgt[1] - y)
        a = F.X650_FIELD["accel"]
        sp = getattr(self, "speed", 5.0)
        vmax = min(sp, math.sqrt(max(2 * a * d, 0.0)))     # 감속해서 경로점에 선다
        self.v = min(vmax, self.v + a * dt)
        step = min(d, self.v * dt)
        if d > 1e-6:
            ux, uy = (tgt[0] - x) / d, (tgt[1] - y) / d
            self._hdg = (math.degrees(math.atan2(ux, uy)) + 360) % 360      # x 동, y 북 → 북 0, 동 90
            push_n, push_e = self.f["push"]
            nx, ny = x + ux * step + push_e * dt * 0.15, y + uy * step + push_n * dt * 0.15
            self._set_xy(nx, ny)
        self.alt += (alt - self.alt) * min(1.0, dt)
        if d < 0.15 or step >= d - 1e-6:
            if advance:
                self.seq += 1
            self.v = 0.0 if advance else self.v

    # ---------------------------------------------------------------- 통신
    def _loop(self):
        mv, m = self.mv, self.m
        last, t_tx = time.time(), 0.0
        while self._run:
            now = time.time()
            self._advance((now - last) * self.rate)
            last = now
            if now - t_tx > 0.1:
                t_tx = now
                try:
                    self._send_state()
                except Exception:  # noqa – 상대 주소를 아직 모름
                    pass
            for _ in range(30):
                msg = m.recv_match(blocking=False)
                if msg is None:
                    break
                self._on(msg)
            time.sleep(0.005)

    def _send_state(self):
        mv, m = self.mv, self.m
        m.mav.heartbeat_send(mv.MAV_TYPE_QUADROTOR, mv.MAV_AUTOPILOT_ARDUPILOTMEGA,
                             (mv.MAV_MODE_FLAG_SAFETY_ARMED if self.armed else 0) | mv.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, self.mode, mv.MAV_STATE_ACTIVE)
        # 보고 위치에 경로 이탈 흔들림 (옆으로 천천히)
        x, y = self._xy()
        wob = self.f["lateral"] * math.sin(self.t * 0.45) if self.armed and self.alt > 0.3 else 0.0
        lat, lon = F.Frame(*self.home).ll(x + wob * 0.7, y + wob * 0.7)
        m.mav.global_position_int_send(int(self.t * 1000) % 2 ** 32, int(round(lat * 1e7)), int(round(lon * 1e7)), 0,
                                       int(round(self.alt * 1000)), 0, 0, 0, 0)
        fix = 6
        if self.f["gps_drop_at"] is not None and self.armed and self.t > self.f["gps_drop_at"]:
            fix = 5
        m.mav.gps_raw_int_send(int(self.t * 1e6), fix, int(round(lat * 1e7)), int(round(lon * 1e7)), 0, 70, 100, 0, 0, 24)
        true_pct = max(0.0, self.start_pct - 100.0 * self.mah / self.cap)
        # ArduCopter 처럼 전원 켤 때 가득 찼다고 보는 경우 (fc_full) 기체 표시는 100 % 에서 시작
        rem = max(0.0, (100.0 if self.f.get("fc_full") else self.start_pct) - 100.0 * self.mah / self.cap)
        cur = 2100 if self.armed and self.alt > 0.3 else (300 if self.armed else 45)
        cell = _pct_to_cell_v(true_pct) - cur / 100.0 * 0.03 / 6      # 팩 내부저항 약 30 mΩ
        vmv = int(round(cell * 6 * 1000))
        m.mav.battery_status_send(0, mv.MAV_BATTERY_FUNCTION_ALL, mv.MAV_BATTERY_TYPE_LIPO, 250, [vmv] + [65535] * 9,
                                  cur, int(self.mah), -1, int(round(rem)))
        pre = 0x10000000
        m.mav.sys_status_send(pre, pre, pre, 250, vmv, cur, int(rem), 0, 0, 0, 0, 0, 0)
        m.mav.vfr_hud_send(self.v, self.v, int(self._hdg) % 360, 45 if self.armed else 0, self.alt, getattr(self, "_vz", 0.0))
        m.mav.ekf_status_report_send(0x01 | 0x02 | 0x04 | 0x08 | 0x10 | 0x20, 0.05, 0.04, 0.03, 0.02, 0.0)
        if int(self.t * 10) % 10 == 0:                     # SiK 무선 모뎀처럼 1 Hz
            m.mav.radio_status_send(180, 175, 40, 42, 100, 0, 0)
        m.mav.mission_current_send(self.seq)
        if int(self.t * 10) % 20 == 0:
            m.mav.home_position_send(int(self.home[0] * 1e7), int(self.home[1] * 1e7), 0, 0, 0, 0, [1, 0, 0, 0], 0, 0, 0)

    def _on(self, msg):
        mv, m = self.mv, self.m
        t = msg.get_type()
        src = (msg.get_srcSystem(), msg.get_srcComponent())
        if t == "PARAM_REQUEST_READ":
            n = msg.param_id if isinstance(msg.param_id, str) else msg.param_id.decode()
            n = n.rstrip("\x00")
            if n in self.params:
                m.mav.param_value_send(n.encode(), float(self.params[n]), mv.MAV_PARAM_TYPE_REAL32, len(self.params), 0)
        elif t == "MISSION_COUNT":
            self._rx = (getattr(msg, "mission_type", 0), int(msg.count), [])
            m.mav.mission_request_int_send(*src, 0, self._rx[0])
        elif t == "MISSION_ITEM_INT" and self._rx is not None:
            mt, n, buf = self._rx
            buf.append(dict(frame=msg.frame, cmd=msg.command, p=[msg.param1, msg.param2, msg.param3, msg.param4],
                            lat=msg.x / 1e7, lon=msg.y / 1e7, alt=msg.z))
            if len(buf) < n:
                m.mav.mission_request_int_send(*src, len(buf), mt)
            else:
                if mt == MT_FENCE:
                    self.fence = buf
                else:
                    self.mission = buf
                self._rx = None
                m.mav.mission_ack_send(*src, mv.MAV_MISSION_ACCEPTED, mt)
        elif t == "MISSION_REQUEST_LIST":
            items = self.fence if getattr(msg, "mission_type", 0) == MT_FENCE else self.mission
            m.mav.mission_count_send(*src, len(items), getattr(msg, "mission_type", 0))
        elif t == "MISSION_REQUEST_INT":
            items = self.fence if getattr(msg, "mission_type", 0) == MT_FENCE else self.mission
            if msg.seq < len(items):
                it = items[msg.seq]
                p = it["p"]
                m.mav.mission_item_int_send(*src, msg.seq, it["frame"], it["cmd"], 0, 1, p[0], p[1], p[2], p[3],
                                            int(round(it["lat"] * 1e7)), int(round(it["lon"] * 1e7)), it["alt"], getattr(msg, "mission_type", 0))
        elif t == "COMMAND_LONG":
            ok = False
            if msg.command == 300 and len(self.mission) >= 3 and not self.armed:
                self.start_auto(); ok = True
            elif msg.command == 511:
                ok = True
            m.mav.command_ack_send(msg.command, mv.MAV_RESULT_ACCEPTED if ok else mv.MAV_RESULT_DENIED)


def _free_port():
    import socket
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        return k.getsockname()[1]


# =============================================================================== 운용 세션 (화면 · 명령줄이 쓴다)
class Session:
    """한 번에 하나의 비행. plan → connect(link|sim|replay) → check → upload → (비행) → report."""

    def __init__(self, out_root="flights"):
        self.out_root = Path(out_root)
        self.lock = threading.Lock()
        self.plan = self.req = self.res = None
        self.src = None            # Link | Replay
        self.kind = None
        self.sim = None
        self.mon = None
        self.checks = None
        self.upload_result = None
        self.battery = None        # battery_state() – 점검 때 기체에서 정한 초기 잔량
        self.err = None
        self._th = None
        self._run = False
        self.dir = None

    # ---------------------------------------------------------------- 계획
    def set_plan(self, req: dict):
        res = F.plan(req)
        with self.lock:
            self.req, self.res = req, res
            self.plan = FlightPlan.from_plan(res, req, name="현장 계획")
            self.checks = self.upload_result = None
            # 연결된 채 다시 계획하면 (예: 기체 잔량으로) 시동 전인 경우에만 분석 기준을 새 계획으로 바꾼다
            if isinstance(self.src, Link) and (self.mon is None or self.mon.t0 is None):
                if self.mon is not None:
                    self.mon.close()
                self.mon = Monitor(self.plan, record_dir=self.dir)
                (self.dir / "request.json").write_text(json.dumps(req, ensure_ascii=False, indent=1), encoding="utf-8")
                (self.dir / "mission.waypoints").write_text(res["waypoints"], encoding="utf-8")
        return dict(ok=True, n_items=len(self.plan.items), mah_pred=round(self.plan.total_mah, 1), time_s=round(self.plan.pred["time_s"], 1))

    # ---------------------------------------------------------------- 연결
    def connect(self, kind, url=None, baud=57600, log=None, speed=5.0, faults=None, request=None):
        self.disconnect()
        if kind == "replay" and request:
            self.req = request              # 재생은 금지구역·배터리만 요청에서 (경로는 로그의 미션)
        self.kind, self.err, self.battery = kind, None, None
        stamp = time.strftime("%Y%m%d_%H%M%S")
        if kind == "replay":
            samples, cmds = read_bin(log)
            if not samples:
                raise ValueError("로그에 위치 기록이 없습니다")
            # 로그의 미션으로 분석 기준을 만든다 (금지구역은 지금 요청에서)
            self.plan = FlightPlan.from_mission(cmds, self.req, name=Path(log).name)
            self.src = Replay(samples, speed=speed)
        else:
            # 계획 없이도 연결해 기체 데이터를 받을 수 있다 (점검·탑재·실시간 분석은 계획이 있어야 함)
            if kind == "sim":
                port = _free_port()
                if self.plan is not None:
                    h = self.plan.path_ll[0]
                    pct = 100.0 * (self.plan.start_mah or self.plan.capacity) / self.plan.capacity
                else:
                    h = tuple((request or self.req or F.EXAMPLE).get("start") or F.EXAMPLE["start"])
                    pct = 95.0
                self.sim = FieldSim(url=f"tcpin:127.0.0.1:{port}", home=h, rate=float(speed), faults=faults, start_pct=pct).start()
                url = f"tcp:127.0.0.1:{port}"
            if not url:
                raise ValueError("연결할 포트·주소를 고르세요")
            serial = not str(url).startswith(("udp", "tcp"))
            bauds = AUTO_BAUDS if serial and str(baud).lower() in ("auto", "0", "") else (int(baud) if serial else 57600,)
            for i, bd in enumerate(bauds):
                try:
                    lk = Link(url, baud=bd)
                except Exception as ex:  # noqa – 포트 없음·사용 중
                    self._stop_sim()
                    raise ValueError(f"포트를 열 수 없습니다 ({url}): {ex}. 다른 프로그램(지상국)이 쓰고 있지 않은지 확인하세요")
                lk.baud = bd if serial else None
                if lk.connect(timeout=10.0 if len(bauds) == 1 else 4.0):
                    self.src = lk
                    break
                lk.close()
            if self.src is None:
                self._stop_sim()
                tried = ", ".join(str(b) for b in bauds) if serial else url
                raise ValueError(f"기체 응답 없음 ({url}{', 속도 ' + tried if serial else ''}). 연결 주소·속도, 텔레메트리 전원을 확인하세요")
        self.dir = (self.out_root / f"{stamp}_{kind}").resolve()
        self.dir.mkdir(parents=True, exist_ok=True)
        if isinstance(self.src, Link):
            self.src.record(self.dir / "telemetry.tlog")
            threading.Thread(target=self._read_vehicle_params, daemon=True).start()
        if self.req:
            (self.dir / "request.json").write_text(json.dumps(self.req, ensure_ascii=False, indent=1), encoding="utf-8")
        if self.res:
            (self.dir / "mission.waypoints").write_text(self.res["waypoints"], encoding="utf-8")
        self.mon = Monitor(self.plan, record_dir=self.dir) if self.plan is not None else None
        self._run = True
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()
        return dict(ok=True, kind=kind, dir=str(self.dir))

    def _read_vehicle_params(self):
        src = self.src
        try:
            if isinstance(src, Link):
                src.read_params(VEHICLE_PARAMS)
        except Exception:  # noqa – 매개변수 응답이 없어도 연결은 유지
            pass

    def _loop(self):
        while self._run:
            try:
                with self.lock:
                    if isinstance(self.src, Replay):
                        for smp in self.src.pending():
                            self.mon.update(smp)
                        if self.src.done and not self.mon.done:
                            self.mon.finish()
                    elif self.src is not None and self.mon is not None:
                        smp = self.src.sample()
                        if smp.get("lat") is not None:
                            self.mon.update(smp)
            except Exception as ex:  # noqa – 분석 오류가 연결을 끊지 않게
                self.err = f"분석 오류: {ex}"
            time.sleep(0.2)

    def _stop_sim(self):
        if self.sim:
            try:
                self.sim.stop()
            except Exception:  # noqa
                pass
            self.sim = None

    def disconnect(self):
        self._run = False
        if self._th:
            self._th.join(timeout=1.0)
        if self.mon and not self.mon.done and self.mon.t0 is not None:
            self.mon.finish()
        elif self.mon:
            self.mon.close()
        if self.src:
            self.src.close()
        self.src = None
        self._stop_sim()

    # ---------------------------------------------------------------- 점검·탑재
    def check(self):
        if not isinstance(self.src, Link):
            raise ValueError("기체(또는 모의 기체)에 연결해야 점검할 수 있습니다")
        if self.plan is None:
            raise ValueError("점검은 계획과 대조합니다. 먼저 ▶ 경로 계획을 하세요 (기체 데이터는 계획 없이도 보입니다)")
        bs = battery_state(self.src.sample(), self.plan.capacity)
        with self.lock:
            self.battery = bs
            # 실시간 분석의 착륙 잔량 예측도 기체에서 정한 초기 잔량으로 (아직 시동 전일 때만)
            if self.mon is not None and self.mon.t0 is None and bs["mah"] is not None:
                self.mon.start_mah = bs["mah"]
        self.checks = [dict(item=a, level=b, msg=c) for a, b, c in preflight(self.src, self.plan, bs)]
        return self.checks

    def upload(self, fence=False):
        if not isinstance(self.src, Link):
            raise ValueError("기체에 연결해야 올릴 수 있습니다")
        if self.plan is None:
            raise ValueError("올릴 계획이 없습니다. 먼저 ▶ 경로 계획을 하세요")
        if self.src.sample().get("armed"):
            raise ValueError("시동이 걸려 있어 미션을 올리지 않습니다")
        out = []
        ok, msg = self.src.upload(self.plan.items, MT_MISSION)
        out.append(dict(item="미션 올리기", level="ok" if ok else "fail", msg=f"{len(self.plan.items)}개 항목, {msg}"))
        if ok:
            out.append(self._verify_one())
        if fence and self.plan.fence:
            fi = fence_items(self.plan.fence)
            ok2, msg2 = self.src.upload(fi, MT_FENCE)
            out.append(dict(item="지오펜스 올리기", level="ok" if ok2 else "fail", msg=f"다각형 {len(self.plan.fence)}개, 꼭짓점 {len(fi)}개, {msg2}"))
            if ok2:
                got = self.src.download(MT_FENCE)
                same = got is not None and len(got) == len(fi) and all(
                    a["cmd"] == b["cmd"] and abs(a["lat"] - b["lat"]) < 2e-7 and abs(a["lon"] - b["lon"]) < 2e-7 for a, b in zip(fi, got))
                out.append(dict(item="지오펜스 대조", level="ok" if same else "fail", msg="기체의 지오펜스가 계획과 같음" if same else "다름"))
                out.append(dict(item="알림", level="warn",
                                msg="지오펜스는 FENCE_ENABLE=1 이어야 동작합니다 (매개변수는 이 프로그램이 바꾸지 않음 – 지상국에서 설정)"))
        self.upload_result = out
        return out

    def _verify_one(self):
        got = self.src.download(MT_MISSION)
        same, diffs = compare_mission(self.plan.items, got)
        return dict(item="미션 대조", level="ok" if same else "fail",
                    msg="기체의 미션이 계획과 한 항목씩 같음" if same else "; ".join(diffs[:5]))

    def verify(self):
        """지상국에서 올린 미션을 내려받아 계획과 대조만 한다."""
        if not isinstance(self.src, Link):
            raise ValueError("기체에 연결해야 대조할 수 있습니다")
        if self.plan is None:
            raise ValueError("대조할 계획이 없습니다. 먼저 ▶ 경로 계획을 하세요")
        r = self._verify_one()
        self.upload_result = [r]
        return r

    def sim_start(self):
        if not self.sim:
            raise ValueError("모의 기체에서만 쓸 수 있습니다 (실기체는 조종사가 시동·AUTO)")
        self.sim.start_auto()
        return dict(ok=True)

    # ---------------------------------------------------------------- 상태
    def state(self):
        with self.lock:
            st = dict(kind=self.kind, connected=self.src is not None, dir=str(self.dir) if self.dir else None, error=self.err,
                      checks=self.checks, upload=self.upload_result, battery=self.battery,
                      plan=None if self.plan is None else dict(name=self.plan.name, path=[list(p) for p in self.plan.path_ll],
                                                               alt=self.plan.alt, speed=self.plan.speed,
                                                               mah_pred=round(self.plan.total_mah, 1), mah_p95=round(self.plan.pred["mah_p95"], 1),
                                                               time_s=round(self.plan.pred["time_s"], 1),
                                                               zones=[dict(name=z.name, margin=z.margin) for z in self.plan.zones]))
            if isinstance(self.src, Link):
                s = self.src.sample()
                st["link"] = dict(age=None if s.get("link_age") is None else round(s["link_age"], 1), url=self.src.url,
                                  statustext=[t for _, t in self.src.statustext[-5:]])
                st["vehicle"] = vehicle_view(self.src, self.plan.capacity if self.plan is not None else None)
            if isinstance(self.src, Replay):
                st["replay"] = dict(i=self.src.i, n=len(self.src.samples), done=self.src.done)
            if self.mon:
                m = dict(self.mon.state)
                m["track"] = [(a / 1e5, b / 1e5) for a, b in self.mon.track[-2000:]]
                m["series"] = self.mon.series[-1500:]
                m["report"] = self.mon.report
                st["mon"] = m
        return st


# =============================================================================== 명령줄 (dpo-field fly | replay)
def _print_report(rep):
    if not rep:
        print("보고서 없음 (시동 기록이 없음)")
        return
    w = max(len(r[0]) for r in rep["rows"])
    for r in rep["rows"]:
        print(f"  {r[0]:<{w}}  {r[1]:>16}  {r[2]:<24} {r[3]}")
    for v in rep["verdict"]:
        print("  →", v)


def cli(a):
    import sys
    if a.cmd == "replay":
        req = json.loads(Path(a.request).read_text(encoding="utf-8")) if a.request else F.EXAMPLE
        samples, cmds = read_bin(a.log)
        if not samples:
            print("로그에 위치 기록이 없습니다"); return 2
        plan = FlightPlan.from_mission(cmds, req, name=Path(a.log).name)
        d = Path(a.flights) / f"{time.strftime('%Y%m%d_%H%M%S')}_replay_{Path(a.log).stem}"
        mon = Monitor(plan, record_dir=d)
        for smp in samples:
            mon.update(smp)
        for e in mon.events:
            if e["level"] != "info" or e["code"] in ("takeoff", "disarm"):
                print(f"  {e['elapsed']:>6} s  {e['level']:<5} {e['msg']}")
        _print_report(mon.finish())
        print("기록:", d)
        return 0
    req = json.loads(Path(a.request).read_text(encoding="utf-8"))
    S = Session(out_root=a.flights)
    S.set_plan(req)
    if a.url == "sim":
        S.connect("sim")
    else:
        S.connect("link", url=a.url, baud=a.baud)
    print("연결:", S.dir)
    time.sleep(1.5)
    fails = 0
    for c in S.check():
        print(f"  [{c['level']:<4}] {c['item']}: {c['msg']}")
        fails += c["level"] == "fail"
    res = S.upload(fence=a.fence) if a.upload else [S.verify()]
    for c in res:
        print(f"  [{c['level']:<4}] {c['item']}: {c['msg']}")
    if fails or any(c["level"] == "fail" for c in res):
        print("점검·대조 실패 항목이 있습니다. 해결 전에는 비행하지 마십시오.")
    if a.url == "sim":
        S.sim_start()
    print("시동·이륙·AUTO 는 조종사가 합니다. 실시간 분석 중 (끝내려면 Ctrl+C)")
    shown = 0
    try:
        while True:
            st = S.state().get("mon") or {}
            ev = st.get("events") or []
            for e in S.mon.events[shown:]:
                print(f"  {e['elapsed'] if e['elapsed'] is not None else '':>6} s  {e['level']:<5} {e['msg']}")
            shown = len(S.mon.events)
            if st:
                sys.stdout.write(f"\r  {st.get('phase', ''):<22} 고도 {st.get('alt', 0):5.1f} m  이탈 {st.get('xtrack') or 0:4.2f} m  "
                                 f"소모 {st.get('mah_used') or 0:6.0f}/{st.get('mah_pred_now') or 0:6.0f} mAh  "
                                 f"예상 착륙 {st.get('end_pct_proj') or 0:5.1f} %   ")
                sys.stdout.flush()
            if st.get("report"):
                print()
                _print_report(st["report"])
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        print()
    S.disconnect()
    print("기록:", S.dir)
    return 0
