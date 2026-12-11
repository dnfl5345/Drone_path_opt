"""현장 모드 – 소규모 시험장(수십~수백 m)의 금지구역 회피 경로와 배터리 소모 예측 (Holybro X650 / ArduCopter).

도시 규모 계획기(WE-LT*, 25 m 격자)는 4–6 m 금지구역·고도 3–15 m 를 다룰 수 없다
(장애물 최소 반경 5 m, 격자 팽창 17.75 m, 최소 고도 30 m). 현장 모드는 격자 없이 연속 좌표에서 계획한다.

  입력  출발점·목적지 (위도, 경도), 금지구역 다각형 + 여유거리, 비행 가능 구역 다각형(선택), 최대 속도, 고도,
        배터리 잔량 (% 또는 mAh), 예비 배터리 [%]
  출력  X650 미션 (.waypoints, QGC WPL 110 – Mission Planner·QGroundControl), 금지구역 지오펜스 (.plan),
        예상 배터리 소모 (mAh, 95 % 상한), 출발 판정, 경로점별 표

방법
  1. 금지구역 i 를 d_i = 여유거리_i + 경로 이탈 + 기체 반경 만큼 팽창한다 (기체 중심이 들어가면 안 되는 영역).
     경로 이탈 0.5 m: 11/27 회피 비행 4회의 계획 경로 대비 최대 0.38 m (RTK Fixed) 에 여유를 둔 값.
     기체 반경 0.52 m: X650 휠베이스 650 mm 의 절반 + 15 in 프로펠러 반경.
  2. 비행 가능 구역은 (경로 이탈 + 기체 반경) 만큼 안쪽으로 줄인다.
  3. 팽창한 다각형의 꼭짓점(팔각 근사, 원 바깥에 외접) 과 줄인 비행 구역의 꼭짓점을 노드로 하는 가시성 그래프에서,
     구간 비용 = 예상 비행 시간 (가감속 포함, 짧은 구간일수록 손해) 으로 최단 시간 경로를 찾는다.
     X650 은 3–7 m/s 에서 전류가 거의 같아 (21±1 A) 소모 mAh 가 비행 시간에 비례하므로 이것이 최소 에너지 경로다.
  4. 각 구간을 실제 팽창 영역(원형 팽창)과 교차 검사하므로 계획 경로의 이격은 d_i 이상이 보장된다.

배터리 모델은 2026-11-27 고성 시험 AUTO 비행 9회 (scripts/fit_field_x650.py → results/field_x650_fit.json) 로 맞춘 값이다.
검증 범위: 총중량 3.8 kg, 속도 3–7 m/s, 고도 3–15 m, 구간 4.8–108 m, 바람 약함(기록 없음), 기온 11월 낮.
이 범위 밖은 외삽이며 경고를 낸다.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

R_E = 6378137.0

# ----------------------------------------------------------------- X650 모델 (11/27 로그로 맞춘 값)
X650_FIELD = dict(
    source="2026-11-27 고성드론비행시험센터 AUTO 비행 9회 (F01–F05, F07–F10), 총중량 3.8 kg, 6S 10000 mAh",
    capacity_mah=10000.0,
    accel=1.372,             # 구간 사다리꼴 모형의 유효 가속도 [m/s²]  (구간 34개, RMSE 0.56 s)
    leg_extra_s=-0.574,      # 구간당 추가 시간 [s]  (경로점에서 완전히 서지 않는 효과로 음수)
    takeoff_c0=0.94, takeoff_per_m=0.405,   # 이륙 시간 = c0 + 고도 × per_m  (WP_SPD_UP 2.5 m/s 와 같음)
    rtl_c0=11.65,            # RTL·착륙의 고정 시간 [s] (RTL_LOIT_TIME 5 s + 착지·정지)
    land_c0=5.4,             # NAV_LAND 의 고정 시간 [s] (RTL 대기 5 s 없음)
    spd_dn=1.5, land_spd=0.5, land_alt_low=10.0,   # WP_SPD_DN, LAND_SPD_MS, LAND_ALT_LOW_M (로그의 매개변수)
    rate_takeoff=6.13, rate_cruise=5.86, rate_descent=5.23,   # 단계별 소모 [mAh/s]
    ground_mah=10.0,         # 시동 ~ 이륙, 착지 ~ 시동 끔 (지상 대기 시간이 길면 더 든다: 시동 후 대기 약 0.15 mAh/s)
    err_p95=0.08,            # 예측 상한 비율. 리브-원-아웃 9회: 평균 절대오차 3.8 %, 가장 적게 본 경우 −6.8 % → 8 %
                             # (표본 9회라 95 % 를 통계적으로 보장하지는 않는다. results/field_x650_validation.json)
    radius_m=0.52, tracking_m=0.5,
    valid=dict(speed=(3.0, 7.0), alt=(3.0, 15.0), wind=7.0),
    # 바람: 순항 소모율 = rate_cruise + rate_per_va × (대기속도 − 설정 속도).  대기속도가 빠를수록 전력이 준다 (전이 양력).
    # 11/27 구간 34개를 Open-Meteo 바람으로 맞춤 (scripts/validate_field_wind.py): 편도 구간 오차 4.9 → 4.0 %.
    rate_per_va=-0.147,
)

LIMITS = dict(speed=(1.0, 10.0), alt=(2.0, 30.0), margin=(0.0, 50.0), extent_m=2000.0, zones=50, vertices=200, height=120.0, vmargin=(0.5, 20.0))


# ----------------------------------------------------------------- 좌표
@dataclass
class Frame:
    lat0: float
    lon0: float

    def xy(self, lat, lon):
        return (math.radians(lon - self.lon0) * R_E * math.cos(math.radians(self.lat0)), math.radians(lat - self.lat0) * R_E)

    def ll(self, x, y):
        return (self.lat0 + math.degrees(y / R_E), self.lon0 + math.degrees(x / (R_E * math.cos(math.radians(self.lat0)))))


# ----------------------------------------------------------------- 시간·에너지 모델
def leg_time(L, v, m=X650_FIELD):
    """경로점 사이 한 구간의 예상 시간 [s] (정지 → 가속 → 정속 → 감속 사다리꼴 + 구간당 보정)."""
    if L <= 1e-9:
        return 0.0
    a = m["accel"]
    t = L / v + v / a if L >= v * v / a else 2.0 * math.sqrt(L / a)
    return max(t + m["leg_extra_s"], L / v)


def descent_time(h, m=X650_FIELD):
    hi = max(h - m["land_alt_low"], 0.0)
    return hi / m["spd_dn"] + min(h, m["land_alt_low"]) / m["land_spd"]


def airspeed(speed, hdg_deg, wind):
    """설정 대지속도로 hdg 방향을 날 때의 대기속도. wind = (북, 동) 불어 가는 방향 성분 [m/s]."""
    c = math.radians(hdg_deg)
    return math.hypot(speed * math.cos(c) - wind[0], speed * math.sin(c) - wind[1])


def predict(legs_m, alt, speed, end="rtl", m=X650_FIELD, headings=None, wind=None):
    """미션 하나의 예상 시간·소모.  legs_m: 수평 구간 길이 [m] 목록 (이륙 지점에서 시작).
    end: 'rtl' (마지막 경로점이 홈 위, RTL 로 착륙) | 'land' (마지막 경로점에서 NAV_LAND).
    headings·wind 를 주면 구간마다 대기속도로 순항 소모율을 고친다 (바람 0 이면 주지 않은 것과 같다)."""
    t_to = m["takeoff_c0"] + m["takeoff_per_m"] * alt
    t_legs = [leg_time(L, speed, m) for L in legs_m]
    t_end = (m["rtl_c0"] if end == "rtl" else m["land_c0"]) + descent_time(alt, m)
    if wind is not None and headings is not None:
        va = [airspeed(speed, h, wind) for h in headings]
        rates = [max(0.5 * m["rate_cruise"], m["rate_cruise"] + m["rate_per_va"] * (v - speed)) for v in va]
    else:
        va, rates = None, [m["rate_cruise"]] * len(t_legs)
    mah = dict(ground=m["ground_mah"], takeoff=t_to * m["rate_takeoff"], cruise=sum(t * q for t, q in zip(t_legs, rates)),
               landing=t_end * m["rate_descent"])
    total = sum(mah.values())
    return dict(time_s=t_to + sum(t_legs) + t_end, airborne_s=t_to + sum(t_legs) + t_end, takeoff_s=t_to, cruise_s=sum(t_legs),
                landing_s=t_end, leg_s=t_legs, leg_airspeed=va, mah=mah, mah_total=total, mah_p95=total * (1.0 + m["err_p95"]))


# ----------------------------------------------------------------- 입력
@dataclass
class Zone:
    name: str
    poly: list            # [(x, y)]
    margin: float
    height: float | None = None   # 장애물 꼭대기 높이 [m, 이륙 지점 지면 기준]. None = 높이와 상관없이 금지 (공역·안전 구역)


@dataclass
class Request:
    start: tuple
    goal: tuple
    zones: list = field(default_factory=list)
    flyable: list | None = None
    speed: float = 5.0
    alt: float = 15.0
    round_trip: bool = True
    capacity_mah: float = 10000.0
    remaining_mah: float | None = None
    reserve_pct: float = 20.0
    radius: float = X650_FIELD["radius_m"]
    tracking: float = X650_FIELD["tracking_m"]
    snap_goal: bool = False
    wind: tuple | None = None          # (북, 동) 불어 가는 방향 성분 [m/s]
    wind_info: dict | None = None
    hex_hybrid: bool = True
    frame: Frame | None = None
    vmargin: float = 2.0               # 장애물 위로 넘을 때 꼭대기와 띄우는 높이 [m] (고도 유지 오차 포함)
    max_alt: float = 30.0              # 넘어가려고 올라갈 수 있는 최대 고도 [m]
    climb_over: bool = True            # 높이가 있는 장애물은 위로 넘는 경로도 계산


def _ll(p, what):
    if isinstance(p, dict):
        p = (p.get("lat"), p.get("lon"))
    if not (isinstance(p, (list, tuple)) and len(p) == 2):
        raise ValueError(f"{what}: [위도, 경도] 가 필요합니다")
    lat, lon = float(p[0]), float(p[1])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"{what}: 위도·경도 범위 밖 ({lat}, {lon})")
    return lat, lon


def parse_request(d: dict) -> Request:
    """JSON 요청 → Request.  키 (괄호는 기본값):
      start, goal              [위도, 경도]
      no_fly                   [{name, polygon: [[위도, 경도], ...], margin_m}]  (margin_m 없으면 default_margin_m)
      default_margin_m         (1.0)
      flyable_area             [[위도, 경도], ...]  (없으면 제한 없음)
      max_speed_ms             (5)    altitude_m (15)    round_trip (true)
      battery                  {remaining_pct | remaining_mah, capacity_mah (10000)}  (없으면 100 %)
      reserve_pct              (20)
      vehicle                  {radius_m (0.52), tracking_error_m (0.5)}
      snap_goal                (false) 목적지가 여유 안에 있으면 가장 가까운 가능 지점으로 옮김
      wind                     {speed_ms, from_deg (불어오는 방향, 북 0° 시계 방향), gust_ms}  (없으면 바람 0)
                               비행 고도의 바람. 기상 예보(지상 10 m)를 쓰면 고도 보정은 호출하는 쪽에서.
      hex_hybrid               (true) 육각형 격자 A* + 펴기 경로도 후보로 계산해 더 빠른 쪽을 고름
      no_fly[].height_m        (없음) 장애물 꼭대기 높이 [m, 이륙 지점 지면 기준]. 없으면 높이와 상관없이 피함 (공역·안전 구역)
      vertical_margin_m        (2.0) 장애물 위로 넘을 때 꼭대기와 띄우는 높이 (고도 유지 오차 포함)
      max_altitude_m           (30)  장애물을 넘으려고 올라갈 수 있는 최대 고도
      climb_over               (true) 높이가 있는 장애물은 옆으로 돌기 / 위로 넘기를 모두 계산해 소모가 적은 쪽을 고름
    """
    if not isinstance(d, dict):
        raise ValueError("요청은 JSON 객체여야 합니다")
    s, g = _ll(d.get("start"), "start"), _ll(d.get("goal"), "goal")
    fr = Frame(*s)
    sp = float(d.get("max_speed_ms", 5.0))
    alt = float(d.get("altitude_m", 15.0))
    if not LIMITS["speed"][0] <= sp <= LIMITS["speed"][1]:
        raise ValueError(f"max_speed_ms 는 {LIMITS['speed'][0]}–{LIMITS['speed'][1]} m/s")
    if not LIMITS["alt"][0] <= alt <= LIMITS["alt"][1]:
        raise ValueError(f"altitude_m 은 {LIMITS['alt'][0]}–{LIMITS['alt'][1]} m")
    dm = float(d.get("default_margin_m", 1.0))
    zones = []
    nf = d.get("no_fly") or []
    if len(nf) > LIMITS["zones"]:
        raise ValueError(f"금지구역은 {LIMITS['zones']}개까지")
    for i, z in enumerate(nf):
        if isinstance(z, list):
            z = dict(polygon=z)
        pts = z.get("polygon") or []
        if not 3 <= len(pts) <= LIMITS["vertices"]:
            raise ValueError(f"no_fly[{i}]: 꼭짓점 3–{LIMITS['vertices']}개가 필요합니다")
        mg = float(z.get("margin_m", dm))
        if not LIMITS["margin"][0] <= mg <= LIMITS["margin"][1]:
            raise ValueError(f"no_fly[{i}]: margin_m 은 {LIMITS['margin'][0]}–{LIMITS['margin'][1]} m")
        h = z.get("height_m")
        h = None if h in (None, "") else float(h)
        if h is not None and not 0.0 <= h <= LIMITS["height"]:
            raise ValueError(f"no_fly[{i}]: height_m 은 0–{LIMITS['height']:g} m (비우면 높이와 상관없이 금지)")
        zones.append(Zone(str(z.get("name", f"Z{i + 1}")), [fr.xy(*_ll(p, f"no_fly[{i}]")) for p in pts], mg, h))
    fly = d.get("flyable_area")
    flyable = [fr.xy(*_ll(p, "flyable_area")) for p in fly] if fly else None
    if flyable is not None and not 3 <= len(flyable) <= LIMITS["vertices"]:
        raise ValueError("flyable_area: 꼭짓점 3개 이상")
    b = d.get("battery") or {}
    cap = float(b.get("capacity_mah", X650_FIELD["capacity_mah"]))
    if cap <= 0:
        raise ValueError("capacity_mah > 0")
    if b.get("remaining_mah") is not None:
        rem = float(b["remaining_mah"])
    else:
        rem = cap * float(b.get("remaining_pct", 100.0)) / 100.0
    if not 0 <= rem <= cap * 1.05:
        raise ValueError("배터리 잔량이 용량 범위 밖입니다")
    wind, wind_info = None, None
    w = d.get("wind")
    if w:
        ws, wd = float(w.get("speed_ms", 0.0)), float(w.get("from_deg", 0.0))
        if not 0 <= ws <= 30:
            raise ValueError("wind.speed_ms 는 0–30 m/s")
        wind = (-ws * math.cos(math.radians(wd)), -ws * math.sin(math.radians(wd)))
        wind_info = dict(speed_ms=ws, from_deg=wd % 360, gust_ms=float(w["gust_ms"]) if w.get("gust_ms") is not None else None)
    veh = d.get("vehicle") or {}
    r = Request(start=s, goal=g, zones=zones, flyable=flyable, speed=sp, alt=alt, round_trip=bool(d.get("round_trip", True)),
                capacity_mah=cap, remaining_mah=rem, reserve_pct=float(d.get("reserve_pct", 20.0)),
                radius=float(veh.get("radius_m", X650_FIELD["radius_m"])), tracking=float(veh.get("tracking_error_m", X650_FIELD["tracking_m"])),
                snap_goal=bool(d.get("snap_goal", False)), wind=wind, wind_info=wind_info,
                hex_hybrid=bool(d.get("hex_hybrid", True)), frame=fr,
                vmargin=float(d.get("vertical_margin_m", 2.0)), max_alt=float(d.get("max_altitude_m", LIMITS["alt"][1])),
                climb_over=bool(d.get("climb_over", True)))
    if not LIMITS["vmargin"][0] <= r.vmargin <= LIMITS["vmargin"][1]:
        raise ValueError(f"vertical_margin_m 은 {LIMITS['vmargin'][0]:g}–{LIMITS['vmargin'][1]:g} m")
    if not alt <= r.max_alt <= LIMITS["alt"][1]:
        raise ValueError(f"max_altitude_m 은 비행 고도({alt:g} m) 이상 {LIMITS['alt'][1]:g} m 이하")
    if r.radius < 0 or r.tracking < 0:
        raise ValueError("vehicle.radius_m, tracking_error_m 은 0 이상")
    ext = max(math.hypot(*p) for p in [fr.xy(*g)] + [q for z in zones for q in z.poly] + (flyable or []))
    if ext > LIMITS["extent_m"]:
        raise ValueError(f"출발점에서 {ext:.0f} m 떨어진 좌표가 있습니다 (현장 모드는 {LIMITS['extent_m']:.0f} m 안)")
    return r


# ----------------------------------------------------------------- 계획
Q_SEG = 2                                          # 팽창 원을 4분원당 2변 (팔각) 으로 근사
OUTSET = 1.0 / math.cos(math.pi / (4 * Q_SEG))     # 다각형이 원 바깥에 외접하도록 늘리는 비율
EPS = 0.05                                         # 노드를 경계에서 띄우는 거리 [m]


def _geometry(r: Request):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    zp, keep, nodes_poly = [], [], []
    for z in r.zones:
        P = Polygon(z.poly)
        if not P.is_valid or P.area <= 0:
            P = P.buffer(0)
            if P.is_empty or P.area <= 0:
                raise ValueError(f"금지구역 {z.name}: 다각형이 올바르지 않습니다")
        d = z.margin + r.tracking + r.radius
        zp.append(P)
        keep.append(P.buffer(d, quad_segs=16))
        nodes_poly.append(P.buffer(d * OUTSET + EPS, quad_segs=Q_SEG))
        # 모서리를 꼭짓점 하나로 도는 후보 (각진 팽창). 경로점 수가 줄어 짧은 구간의 가감속 손해가 줄 수 있다 –
        # 어느 쪽이 빠른지는 탐색이 고른다. ArduCopter WP_RADIUS(기본 2 m) 보다 짧은 구간이 생기는 것도 줄인다.
        nodes_poly.append(P.buffer(d + EPS, join_style="mitre", mitre_limit=3.0))
    keepout = unary_union(keep) if keep else None
    fly = None
    if r.flyable:
        F = Polygon(r.flyable)
        if not F.is_valid:
            F = F.buffer(0)
        fly = F.buffer(-(r.tracking + r.radius), join_style="mitre")
        if fly.is_empty:
            raise ValueError("비행 가능 구역이 (경로 이탈 + 기체 반경) 보다 좁습니다")
        nodes_poly.append(F.buffer(-(r.tracking + r.radius + EPS), join_style="mitre"))
    return zp, keep, keepout, fly, nodes_poly


def _free_checker(keepout, fly):
    from shapely import prepare
    from shapely.geometry import LineString, Point
    if keepout is not None:
        prepare(keepout)
    if fly is not None:
        prepare(fly)

    def point_ok(p):
        P = Point(p)
        return (keepout is None or not keepout.contains(P)) and (fly is None or fly.covers(P))

    def seg_ok(a, b):
        if math.dist(a, b) < 1e-9:
            return True
        L = LineString([a, b])
        if keepout is not None and keepout.intersects(L) and keepout.intersection(L).length > 1e-6:
            return False
        if keepout is not None and keepout.contains(L.interpolate(0.5, normalized=True)):
            return False
        return fly is None or fly.covers(L)

    return point_ok, seg_ok


def _nearest_free(p, keepout, fly):
    """p 에서 가장 가까운 '가능' 지점 (경계에서 EPS 안쪽)."""
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    free = None
    if fly is not None:
        free = fly.buffer(-EPS)
        if keepout is not None:
            free = free.difference(keepout.buffer(EPS))
    elif keepout is not None:
        P = Point(p)
        bnd = keepout.buffer(EPS).exterior if keepout.geom_type == "Polygon" else keepout.buffer(EPS).boundary
        q = nearest_points(bnd, P)[0]
        return (q.x, q.y)
    if free is None or free.is_empty:
        return None
    q = nearest_points(free, Point(p))[0]
    return (q.x, q.y)


def _dijkstra(nodes, seg_ok, cost):
    n = len(nodes)
    dist = [math.inf] * n
    prev = [-1] * n
    dist[0] = 0.0
    hq = [(0.0, 0)]
    adj_cache = {}
    while hq:
        dcur, u = heapq.heappop(hq)
        if dcur > dist[u]:
            continue
        if u == 1:
            break
        for v in range(n):
            if v == u:
                continue
            key = (min(u, v), max(u, v))
            ok = adj_cache.get(key)
            if ok is None:
                ok = adj_cache[key] = seg_ok(nodes[u], nodes[v])
            if not ok:
                continue
            nd = dcur + cost(nodes[u], nodes[v])
            if nd < dist[v] - 1e-9:
                dist[v], prev[v] = nd, u
                heapq.heappush(hq, (nd, v))
    if not math.isfinite(dist[1]):
        return None
    path, k = [], 1
    while k != -1:
        path.append(nodes[k])
        k = prev[k]
    return path[::-1]


def _clearance(path, zp, names):
    from shapely.geometry import LineString, Point
    geom = LineString(path) if len(path) > 1 else Point(path[0])
    return {nm: round(float(P.distance(geom)), 3) for nm, P in zip(names, zp)}


def plan(req: dict | Request) -> dict:
    """현장 모드 경로 계획 (3차원). 반환 dict 는 JSON 으로 그대로 직렬화할 수 있다.

    높이가 있는 장애물은 (1) 비행 고도에서 옆으로 돌기 (2) 꼭대기 + 수직 여유 고도로 올라 위로 넘기를 모두 계산해
    예상 소모가 가장 적은 고도·경로를 고른다. 높이가 없는 금지구역은 어느 고도에서든 피한다.
    고도는 미션 전체에서 하나 (이륙 지점에서 수직 상승 → 그 고도로 순항 → 수직 하강): ArduCopter 미션·RTL 과 같은 단순한 모양."""
    from dataclasses import replace
    r = parse_request(req) if isinstance(req, dict) else req
    d_h = lambda z: z.margin + r.tracking + r.radius  # noqa: E731
    cands = [r.alt]
    if r.climb_over:
        for z in r.zones:
            if z.height is not None:
                a = math.ceil((z.height + r.vmargin) * 2.0) / 2.0          # 0.5 m 단위로 올림
                if r.alt < a <= r.max_alt + 1e-9:
                    cands.append(a)
    cands = sorted(set(cands))
    tried, err0 = [], None
    for A in cands:
        active = [z for z in r.zones if z.height is None or z.height + r.vmargin > A + 1e-9]
        over = [z for z in r.zones if z not in active]
        # 위로 넘는 장애물 바로 옆에서 수직 이착륙하지 않게: 출발점(왕복이면 착륙도 여기) · 편도 목적지는 그 장애물에서 수평 여유를 지킨다
        bad = None
        if over:
            from shapely.geometry import Point, Polygon
            pts = [(0.0, 0.0)] + ([] if r.round_trip else [r.frame.xy(*r.goal)])
            for z in over:
                P = Polygon(z.poly).buffer(0)
                if any(P.distance(Point(q)) < d_h(z) - 1e-6 for q in pts):
                    bad = f"{z.name} 바로 옆에서 수직 이착륙"
                    break
        if bad:
            tried.append(dict(altitude_m=A, over=[z.name for z in over], avoid=[z.name for z in active], ok=False, why=bad))
            continue
        try:
            res = _plan2d(replace(r, zones=active, alt=A))
        except ValueError as ex:
            if A == r.alt:
                err0 = ex
            tried.append(dict(altitude_m=A, over=[z.name for z in over], avoid=[z.name for z in active], ok=False, why=str(ex)))
            continue
        tried.append(dict(altitude_m=A, over=[z.name for z in over], avoid=[z.name for z in active], ok=True, res=res,
                          time_s=res["time_s"], mah=res["battery"]["predicted_mah"], mah_p95=res["battery"]["predicted_mah_p95"],
                          length_m=res["one_way_m"], n_waypoints=res["n_waypoints"]))
    good = [t for t in tried if t["ok"]]
    if not good:
        if len(cands) > 1:
            raise ValueError("금지구역을 옆으로 돌거나 위로 넘는 경로가 모두 없습니다: " +
                             "; ".join(f"{t['altitude_m']:g} m – {t['why']}" for t in tried))
        raise err0 or ValueError("경로가 없습니다")
    best = min(good, key=lambda t: (t["mah"], t["altitude_m"]))
    res = best["res"]
    A = best["altitude_m"]
    fr = r.frame
    over_names = set(best["over"])
    zones3d = []
    for z in r.zones:
        mode = "nofly" if z.height is None else ("over" if z.name in over_names else "avoid")
        zones3d.append(dict(name=z.name, polygon=[[round(a, 8), round(b, 8)] for a, b in (fr.ll(*c) for c in z.poly)],
                            height_m=z.height, margin_m=z.margin, mode=mode))
    vclear = {z.name: round(A - z.height, 2) for z in r.zones if z.name in over_names}
    res["clearance"]["vertical_m"] = vclear
    res["clearance"]["vertical_required_m"] = r.vmargin
    if over_names:
        res["warnings"].insert(0, f"장애물 {', '.join(sorted(over_names))} 위로 넘어갑니다: 고도 {A:g} m (꼭대기에서 {min(vclear.values()):.1f} m 위)")
    if A > r.alt:
        res["warnings"].append(f"비행 고도를 {r.alt:g} m → {A:g} m 로 올렸습니다 (돌아가는 것보다 예상 소모가 적음)")
    tall = [z.height for z in r.zones if z.height is not None]
    if tall:
        res["fc_settings"] += (f" 비상 RTL 은 홈으로 직선 복귀하므로 RTL_ALT 를 장애물 최고 높이 + 수직 여유 이상 "
                               f"({math.ceil(max(tall) + r.vmargin):d} m 이상, 매개변수 단위 cm) 으로.")
    res["three_d"] = dict(
        altitude_m=A, base_altitude_m=r.alt, max_altitude_m=r.max_alt, vertical_margin_m=r.vmargin, zones=zones3d,
        flyable=[[round(a, 8), round(b, 8)] for a, b in (fr.ll(*c) for c in r.flyable)] if r.flyable else None,
        alternatives=[{k: v for k, v in t.items() if k != "res"} | dict(chosen=t is best) for t in tried],
        note="고도는 이륙 지점 지면 기준. 이륙 지점에서 수직 상승 → 같은 고도로 순항 → (왕복) 같은 길로 돌아와 RTL 착륙 / (편도) 목적지에 수직 착륙")
    return res


def _plan2d(r: Request) -> dict:
    """한 고도에서의 수평 경로 계획 (r.zones 는 이 고도에서 피해야 하는 구역만)."""
    fr = r.frame
    warn = []
    zp, keep, keepout, fly, nodes_poly = _geometry(r)
    point_ok, seg_ok = _free_checker(keepout, fly)
    S = (0.0, 0.0)
    G = fr.xy(*r.goal)
    if not point_ok(S):
        raise ValueError("출발점이 금지구역 여유(여유거리 + 경로 이탈 + 기체 반경) 안 또는 비행 가능 구역 밖에 있습니다")
    goal_moved = None
    if not point_ok(G):
        q = _nearest_free(G, keepout, fly)
        if q is None:
            raise ValueError("목적지 주변에 비행 가능한 지점이 없습니다")
        sugg = fr.ll(*q)
        if not r.snap_goal:
            raise ValueError(f"목적지가 금지구역 여유 안 또는 비행 가능 구역 밖에 있습니다. 가장 가까운 가능 지점: "
                             f"{sugg[0]:.8f}, {sugg[1]:.8f} ({math.dist(G, q):.2f} m 이동). snap_goal=true 면 이 지점으로 계획합니다")
        warn.append(f"목적지를 {math.dist(G, q):.2f} m 옮겼습니다 (금지구역 여유 밖으로)")
        goal_moved = dict(original=list(r.goal), moved=[round(sugg[0], 8), round(sugg[1], 8)], shift_m=round(math.dist(G, q), 2))
        G = q
    nodes = [S, G]
    for P in nodes_poly:
        polys = [P] if P.geom_type == "Polygon" else list(P.geoms)
        for pp in polys:
            for ring in [pp.exterior] + list(pp.interiors):
                for c in list(ring.coords)[:-1]:
                    if point_ok(c):
                        nodes.append((float(c[0]), float(c[1])))
    cost = lambda a, b: leg_time(math.dist(a, b), r.speed)  # noqa: E731
    path = _dijkstra(nodes, seg_ok, cost)
    planner = "visibility"
    if r.hex_hybrid:
        # 육각형 격자 후보: 가시성 그래프의 노드는 팽창 다각형 꼭짓점뿐이라, 꺾임이 적은 경로(노드가 빈 공간에 있는)를
        # 못 찾을 때가 있다. 활주로 무작위 176 배치 중 14 % 에서 육각형+펴기가 중앙값 3.3 % 빨랐다 (scripts/hex_field_compare.py).
        from .hexgrid import plan_path as hex_plan
        ptime = lambda p: sum(cost(a, b) for a, b in zip(p[:-1], p[1:]))  # noqa: E731
        if fly is not None:
            bnd = fly.bounds
        else:
            xs = [S[0], G[0]] + [c[0] for z in r.zones for c in z.poly]
            ys = [S[1], G[1]] + [c[1] for z in r.zones for c in z.poly]
            pad = 3.0 + max([z.margin for z in r.zones] + [0.0]) + r.tracking + r.radius
            bnd = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        for size in (0.5, 1.0, 2.0):
            hp = hex_plan(size, S, G, keepout, fly, seg_ok, bnd)
            if hp is not None and (path is None or ptime(hp) < ptime(path) - 1e-6):
                path, planner = hp, f"hex{size:g}"
    if path is None:
        raise ValueError("출발점에서 목적지까지 금지구역 여유를 지키는 경로가 없습니다 (여유거리·비행 가능 구역을 확인하세요)")
    out_legs = [math.dist(a, b) for a, b in zip(path[:-1], path[1:])]
    full = path + path[-2::-1] if r.round_trip else path
    legs = [math.dist(a, b) for a, b in zip(full[:-1], full[1:])]
    hdgs = [(math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) + 360) % 360 for a, b in zip(full[:-1], full[1:])]
    pr = predict(legs, r.alt, r.speed, end="rtl" if r.round_trip else "land", headings=hdgs, wind=r.wind)
    # 검증 범위
    lo, hi = X650_FIELD["valid"]["speed"]
    if not lo <= r.speed <= hi:
        warn.append(f"속도 {r.speed:g} m/s 는 실측 범위({lo:g}–{hi:g} m/s) 밖이라 배터리 예측이 외삽입니다")
    lo, hi = X650_FIELD["valid"]["alt"]
    if not lo <= r.alt <= hi:
        warn.append(f"고도 {r.alt:g} m 는 실측 범위({lo:g}–{hi:g} m) 밖이라 배터리 예측이 외삽입니다")
    if r.wind_info:
        wv = X650_FIELD["valid"]["wind"]
        if r.wind_info["speed_ms"] > wv:
            warn.append(f"바람 {r.wind_info['speed_ms']:g} m/s 는 실측 범위(≤ {wv:g} m/s) 밖이라 배터리 예측이 외삽입니다")
        g = r.wind_info.get("gust_ms")
        if g is not None and g + r.speed > 15.0:
            warn.append(f"돌풍 {g:g} m/s + 설정 속도 {r.speed:g} m/s: 기울기 한계(ANGLE_MAX 30°)에 가까울 수 있습니다")
    if r.speed > 7.0:
        warn.append("7 m/s 에서 기울기 25° (ANGLE_MAX 30°) – 더 빠르면 바람에 따라 속도를 못 낼 수 있습니다")
    short = [L for L in out_legs if L < r.speed * r.speed / X650_FIELD["accel"]]
    if short:
        warn.append(f"{len(short)}개 구간이 짧아 설정 속도 {r.speed:g} m/s 에 이르지 못합니다 (최단 {min(short):.1f} m)")
    rem_after = r.remaining_mah - pr["mah_total"]
    rem_after95 = r.remaining_mah - pr["mah_p95"]
    pct = lambda v: 100.0 * v / r.capacity_mah  # noqa: E731
    go = pct(rem_after95) >= r.reserve_pct
    decision = dict(go=go, word="가능" if go else "불가",
                    reason=(f"95 % 상한 소모 후 잔량 {pct(rem_after95):.1f} % {'≥' if go else '<'} 예비 {r.reserve_pct:g} %"))
    names = [z.name for z in r.zones]
    clear = _clearance(path, zp, names)
    need = {z.name: round(z.margin + r.tracking + r.radius, 3) for z in r.zones}
    for nm in names:      # 계획 자체의 안전 점검 (실패하면 버그)
        if clear[nm] + 1e-3 < need[nm]:
            raise RuntimeError(f"내부 오류: 계획 경로가 {nm} 에 {clear[nm]:.2f} m (필요 {need[nm]:.2f} m)")
    ll_path = [fr.ll(*p) for p in path]
    ll_full = [fr.ll(*p) for p in full]
    mission = mission_items(ll_full, r.alt, r.speed, r.round_trip)
    t_cum, rows = 0.0, []
    tl = pr["leg_s"]
    for k, (lat, lon) in enumerate(ll_full):
        if k > 0:
            t_cum += tl[k - 1]
        rows.append(dict(seq=k, lat=round(lat, 8), lon=round(lon, 8), leg_m=round(legs[k - 1], 2) if k else 0.0,
                         t_s=round(pr["takeoff_s"] + t_cum, 1)))
    return dict(
        ok=True, vehicle="Holybro X650 (ArduCopter) – 현장 모드", model=X650_FIELD["source"],
        path=[[round(a, 8), round(b, 8)] for a, b in ll_path],
        mission_path=[[round(a, 8), round(b, 8)] for a, b in ll_full], table=rows,
        planner=planner, wind=r.wind_info,
        leg_airspeed_ms=[round(v, 2) for v in pr["leg_airspeed"]] if pr["leg_airspeed"] else None,
        length_m=round(sum(legs), 2), one_way_m=round(sum(out_legs), 2), n_waypoints=len(full) - 1,
        speed_ms=r.speed, altitude_m=r.alt, round_trip=r.round_trip,
        time_s=round(pr["time_s"], 1),
        battery=dict(capacity_mah=r.capacity_mah, start_mah=round(r.remaining_mah, 1), start_pct=round(pct(r.remaining_mah), 1),
                     predicted_mah=round(pr["mah_total"], 1), predicted_mah_p95=round(pr["mah_p95"], 1),
                     breakdown_mah={k: round(v, 1) for k, v in pr["mah"].items()},
                     end_pct=round(pct(rem_after), 1), end_pct_p95=round(pct(rem_after95), 1), reserve_pct=r.reserve_pct),
        decision=decision,
        clearance=dict(planned_min_m=clear, required_m=need,
                       note="계획 경로(기체 중심)와 금지구역 경계 사이 최소 거리. 필요값 = 여유거리 + 경로 이탈 + 기체 반경"),
        buffer=dict(tracking_error_m=r.tracking, vehicle_radius_m=r.radius),
        goal_moved=goal_moved, warnings=warn,
        waypoints=waypoints_text(mission),
        fence_plan=fence_plan(r, zp),
        fc_settings=("FC 지오펜스 함께 사용 권장: FENCE_ENABLE=1, FENCE_TYPE 에 다각형(4) 포함, "
                     "FENCE_ACTION 은 금지구역을 가로지르지 않는 동작(4 Brake 등)을 현장과 협의. "
                     "BATT_LOW_MAH·BATT_CRT_MAH 도 0 이 아닌 값으로 (11/27 로그는 둘 다 0)."))


# ----------------------------------------------------------------- 출력 파일
FRAME_ABS, FRAME_REL = 0, 3
CMD = dict(WAYPOINT=16, RTL=20, LAND=21, TAKEOFF=22, CHANGE_SPEED=178)


def mission_items(ll_full, alt, speed, round_trip):
    """11/27 비행과 같은 구성: 홈 → 이륙 → 속도 변경 → 경로점 … → (왕복) 홈 위 경로점 + RTL / (편도) 착륙."""
    lat0, lon0 = ll_full[0]
    it = [dict(frame=FRAME_ABS, cmd=CMD["WAYPOINT"], p=[0, 0, 0, 0], lat=lat0, lon=lon0, alt=0.0),
          dict(frame=FRAME_REL, cmd=CMD["TAKEOFF"], p=[0, 0, 0, 0], lat=lat0, lon=lon0, alt=alt),
          dict(frame=FRAME_REL, cmd=CMD["CHANGE_SPEED"], p=[1, speed, -1, 0], lat=0.0, lon=0.0, alt=0.0)]
    for lat, lon in ll_full[1:]:
        it.append(dict(frame=FRAME_REL, cmd=CMD["WAYPOINT"], p=[0, 0, 0, 0], lat=lat, lon=lon, alt=alt))
    if round_trip:
        it.append(dict(frame=FRAME_REL, cmd=CMD["RTL"], p=[0, 0, 0, 0], lat=0.0, lon=0.0, alt=0.0))
    else:
        lat, lon = ll_full[-1]
        it.append(dict(frame=FRAME_REL, cmd=CMD["LAND"], p=[0, 0, 0, 0], lat=lat, lon=lon, alt=0.0))
    return it


def waypoints_text(items):
    """QGC WPL 110 (Mission Planner '.waypoints')."""
    lines = ["QGC WPL 110"]
    for i, it in enumerate(items):
        p = it["p"]
        lines.append("\t".join([str(i), "1" if i == 0 else "0", str(it["frame"]), str(it["cmd"]),
                                *(f"{float(v):.8f}" for v in p), f"{it['lat']:.8f}", f"{it['lon']:.8f}", f"{it['alt']:.6f}", "1"]))
    return "\n".join(lines) + "\n"


def fence_plan(r: Request, zp):
    """QGroundControl .plan (geoFence) – 금지구역을 '여유거리' 만큼 넓힌 배제 다각형 + 비행 가능 구역(포함 다각형).
    기체 중심이 이 선을 넘으면 FC 가 FENCE_ACTION 을 실행한다. 계획 경로는 이 선에서 (경로 이탈 + 기체 반경) 더 떨어져 있다."""
    fr = r.frame
    polys = []
    for z, P in zip(r.zones, zp):
        Q = P.buffer(z.margin, join_style="mitre") if z.margin > 0 else P
        polys.append(dict(inclusion=False, version=1, polygon=[list(map(lambda v: round(v, 8), fr.ll(*c))) for c in list(Q.exterior.coords)[:-1]]))
    if r.flyable:
        polys.append(dict(inclusion=True, version=1, polygon=[list(map(lambda v: round(v, 8), fr.ll(*c))) for c in r.flyable]))
    return dict(fileType="Plan", groundStation="drone-path-opt field", version=1,
                mission=dict(version=2, firmwareType=3, vehicleType=2, cruiseSpeed=r.speed, hoverSpeed=r.speed,
                             plannedHomePosition=[r.start[0], r.start[1], 0], items=[]),
                geoFence=dict(version=2, circles=[], polygons=polys),
                rallyPoints=dict(version=2, points=[]))


def write_outputs(res: dict, out_dir, stem="field"):
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    files = {}
    (d / f"{stem}.waypoints").write_text(res["waypoints"], encoding="utf-8")
    files["waypoints"] = str(d / f"{stem}.waypoints")
    (d / f"{stem}_fence.plan").write_text(json.dumps(res["fence_plan"], ensure_ascii=False, indent=1), encoding="utf-8")
    files["fence_plan"] = str(d / f"{stem}_fence.plan")
    csv = ["seq,lat,lon,leg_m,t_s"] + [f"{r['seq']},{r['lat']:.8f},{r['lon']:.8f},{r['leg_m']},{r['t_s']}" for r in res["table"]]
    (d / f"{stem}.csv").write_text("\n".join(csv) + "\n", encoding="utf-8")
    files["csv"] = str(d / f"{stem}.csv")
    summ = {k: v for k, v in res.items() if k not in ("waypoints", "fence_plan")}
    summ["files"] = files
    (d / f"{stem}_result.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    files["result"] = str(d / f"{stem}_result.json")
    return files


# ----------------------------------------------------------------- HTTP (MAaaS 호출용)
STATIC = Path(__file__).resolve().parent / "webapp" / "static"
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".png": "image/png", ".txt": "text/plain; charset=utf-8"}


def serve(host="127.0.0.1", port=8766, open_browser=False, flights_dir="flights"):
    """GET  /                    현장 운용 화면 (지도에서 구역 입력 → 계획 → 파일 저장 → 기체 연결·점검·탑재 → 실시간 분석)
    POST /api/field/plan  (요청 JSON → 결과 JSON, 오류는 400 {ok:false, error})
    GET  /api/field/health · /api/field/example
    비행 운용 (dpo.field_ops):
    GET  /api/field/ops/state · /api/field/ops/ports · /api/field/ops/file/<telemetry.csv|events.jsonl|report.json>
    POST /api/field/ops/plan {요청} · connect {kind: link|sim|replay, url, baud, log, speed, faults} · check · upload {fence}
         · verify · sim_start · disconnect · log (BIN 파일 본문 → 서버에 저장한 경로)"""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    ops = {}

    def session():
        if "s" not in ops:
            from .field_ops import Session
            ops["s"] = Session(out_root=flights_dir)
        return ops["s"]

    class H(BaseHTTPRequestHandler):
        def _send(self, code, obj):
            b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _file(self, rel):
            p = (STATIC / rel).resolve()
            if STATIC.resolve() not in p.parents or not p.is_file() or p.suffix not in MIME:
                return self._send(404, dict(ok=False, error="없는 파일"))
            b = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", MIME[p.suffix])
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/field"):
                return self._file("field.html")
            if path.startswith("/static/"):
                return self._file(path[len("/static/"):])
            if path == "/api/field/health":
                return self._send(200, dict(ok=True, mode="field", model=X650_FIELD["source"]))
            if path == "/api/field/ops/state":
                return self._send(200, session().state())
            if path == "/api/field/ops/ports":
                try:
                    from serial.tools import list_ports
                    ports = [dict(device=p.device, desc=p.description) for p in list_ports.comports()]
                except Exception:  # noqa – pyserial 없음
                    ports = []
                return self._send(200, dict(ok=True, ports=ports))
            if path.startswith("/api/field/ops/file/"):
                name = path.rsplit("/", 1)[1]
                d = session().dir
                if name not in ("telemetry.csv", "events.jsonl", "report.json", "request.json", "mission.waypoints") or not d or not (Path(d) / name).is_file():
                    return self._send(404, dict(ok=False, error="없는 파일"))
                b = (Path(d) / name).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8" if name.endswith(".csv") else "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{Path(d).name}_{name}"')
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            if path == "/api/field/example":
                ex = dict(EXAMPLE)
                if "runway=1" in self.path:
                    ex["flyable_area"] = RUNWAY_ASSUMED
                return self._send(200, ex)
            self._send(404, dict(ok=False, error="없는 경로"))

        def do_POST(self):
            if self.path.startswith("/api/field/ops/"):
                return self._ops(self.path[len("/api/field/ops/"):].split("?", 1)[0])
            if self.path != "/api/field/plan":
                return self._send(404, dict(ok=False, error="없는 경로"))
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n > 2_000_000:
                    raise ValueError("요청이 너무 큽니다")
                req = json.loads(self.rfile.read(n).decode("utf-8"))
                self._send(200, plan(req))
            except (ValueError, json.JSONDecodeError) as ex:
                self._send(400, dict(ok=False, error=str(ex)))

        def _ops(self, act):
            S = session()
            try:
                n = int(self.headers.get("Content-Length", 0))
                if act == "log":                                    # 비행 로그 올리기 (재생 분석용)
                    if n > 500_000_000:
                        raise ValueError("로그가 너무 큽니다")
                    d = Path(flights_dir) / "_logs"
                    d.mkdir(parents=True, exist_ok=True)
                    nm = Path(self.headers.get("X-Filename", "log.BIN")).name
                    nm = "".join(c for c in nm if c.isalnum() or c in "._-") or "log.BIN"
                    f = d / nm
                    with open(f, "wb") as o:
                        left = n
                        while left > 0:
                            b = self.rfile.read(min(left, 1 << 20))
                            if not b:
                                break
                            o.write(b); left -= len(b)
                    return self._send(200, dict(ok=True, path=str(f)))
                if n > 2_000_000:
                    raise ValueError("요청이 너무 큽니다")
                body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
                if act == "plan":
                    out = S.set_plan(body)
                elif act == "connect":
                    out = S.connect(body.get("kind", "link"), url=body.get("url"), baud=body.get("baud", "auto"), log=body.get("log"),
                                    speed=float(body.get("speed", 1.0 if body.get("kind") != "replay" else 5.0)), faults=body.get("faults"),
                                    request=body.get("request"))
                elif act == "check":
                    out = dict(ok=True, checks=S.check(), battery=S.battery)
                elif act == "upload":
                    out = dict(ok=True, upload=S.upload(fence=bool(body.get("fence", False))))
                elif act == "verify":
                    out = dict(ok=True, verify=S.verify())
                elif act == "sim_start":
                    out = S.sim_start()
                elif act == "disconnect":
                    S.disconnect()
                    out = dict(ok=True)
                else:
                    return self._send(404, dict(ok=False, error="없는 동작"))
                self._send(200, out)
            except (ValueError, RuntimeError, OSError, json.JSONDecodeError) as ex:
                self._send(400, dict(ok=False, error=str(ex)))

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer((host, port), H)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{srv.server_address[1]}"
    print(f"현장 운용 화면: {url}/", flush=True)
    print(f"현장 모드 API: {url}/api/field/plan (POST)   끝내려면 Ctrl+C", flush=True)
    if open_browser:
        import webbrowser
        webbrowser.open(url + "/")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# 고성 11/27 회피 시험과 같은 배치 (금지구역 좌표는 업체가 RTK Fixed 로 측정)
EXAMPLE = dict(
    start=[35.0204137, 128.3891060], goal=[35.0207114, 128.3890769],
    no_fly=[dict(name="A", margin_m=1.0, polygon=[[35.02061982, 128.38912008], [35.02061343, 128.38904752],
                                                 [35.02066529, 128.38903704], [35.02067578, 128.38911036]]),
            dict(name="B", margin_m=1.0, polygon=[[35.02073000, 128.38911787], [35.02072470, 128.38907830],
                                                 [35.02076164, 128.38907046], [35.02076786, 128.38911078]])],
    max_speed_ms=3.0, altitude_m=3.0, round_trip=True, battery=dict(remaining_pct=95, capacity_mah=10000), reserve_pct=20,
    snap_goal=True)

# 활주로(비행 가능 구역) – 실측이 아님. F02 비행 방향을 축으로, 구역 A 서쪽 변을 서쪽 가장자리로 둔 20 × 200 m 가정
# (scripts/field_goseong_demo.py). 업체에서 RTK 꼭짓점을 받으면 바꿔야 한다.
RUNWAY_ASSUMED = [[35.02016561, 128.38910031], [35.02195266, 128.38887402], [35.02197119, 128.38909223], [35.02018414, 128.38931853]]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dpo-field", description="현장 모드: 소규모 시험장 금지구역 회피 경로 + X650 배터리 예측")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="요청 JSON → .waypoints · 지오펜스 .plan · 결과 JSON")
    p.add_argument("request", help="요청 JSON 파일 ('-' 이면 표준입력)")
    p.add_argument("--out", default=None, help="파일을 쓸 폴더 (없으면 결과 JSON 만 출력)")
    p.add_argument("--stem", default="field")
    s = sub.add_parser("serve", help="현장 운용 화면 + HTTP API (MAaaS 호출용)")
    s.add_argument("--host", default="127.0.0.1", help="다른 PC·태블릿에서 접속하려면 0.0.0.0")
    s.add_argument("--port", type=int, default=8766)
    s.add_argument("--open", action="store_true", help="실행하면서 브라우저로 화면을 엶")
    s.add_argument("--flights", default="flights", help="비행 기록 폴더 (기본 ./flights)")
    f = sub.add_parser("fly", help="기체 연결 → 점검 → (선택) 미션·지오펜스 올리기 → 실시간 분석 (화면 없이 터미널)")
    f.add_argument("request", help="요청 JSON (계획을 다시 계산해 기준으로 씀)")
    f.add_argument("--url", default="COM5", help="COMx (텔레메트리, --baud), udpin:0.0.0.0:14550, tcp:127.0.0.1:5760 (SITL), sim (모의 기체)")
    f.add_argument("--baud", type=int, default=57600)
    f.add_argument("--upload", action="store_true", help="미션을 올리고 기체에서 다시 받아 대조 (없으면 대조만)")
    f.add_argument("--fence", action="store_true", help="지오펜스도 올림")
    f.add_argument("--flights", default="flights")
    r = sub.add_parser("replay", help="비행 로그(.BIN) 를 같은 실시간 분석기로 다시 분석 → 보고서")
    r.add_argument("log")
    r.add_argument("--request", default=None, help="금지구역·배터리 정보가 든 요청 JSON (없으면 고성 11/27 예시)")
    r.add_argument("--flights", default="flights")
    sub.add_parser("example", help="예시 요청 JSON (고성 11/27 배치) 출력")
    a = ap.parse_args(argv)
    if a.cmd == "example":
        print(json.dumps(EXAMPLE, ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "serve":
        serve(a.host, a.port, a.open, a.flights)
        return 0
    if a.cmd in ("fly", "replay"):
        from . import field_ops
        return field_ops.cli(a)
    try:
        txt = sys.stdin.read() if a.request == "-" else Path(a.request).read_text(encoding="utf-8")
        res = plan(json.loads(txt))
    except (ValueError, json.JSONDecodeError, OSError) as ex:
        print(json.dumps(dict(ok=False, error=str(ex)), ensure_ascii=False))
        return 2
    if a.out:
        res["files"] = write_outputs(res, a.out, a.stem)
    show = {k: v for k, v in res.items() if k not in ("waypoints", "fence_plan", "table")}
    print(json.dumps(show, ensure_ascii=False, indent=1))
    return 0 if res["decision"]["go"] else 1


if __name__ == "__main__":
    sys.exit(main())
