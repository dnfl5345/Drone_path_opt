"""현장 모드(dpo.field) X650 시간·전류 모델을 실비행 로그로 맞춘다.

입력: ArduCopter .BIN 로그 (AUTO 미션: 이륙 → 속도 변경 → 경로점들 → RTL) 여러 개
출력: 비행 단계별 실측 (이륙·구간·RTL 시간과 mAh) 표와 맞춘 계수 → results/field_x650_fit.json

사용: python scripts/fit_field_x650.py <로그 폴더> [--out results/field_x650_fit.json]
     (로그 폴더 아래의 *.BIN 을 모두 찾는다. 2026-11-27 고성 시험 자료로 맞춘 값이 dpo/field.py 의 기본값이다)

pymavlink 가 필요하다 (pip install pymavlink).
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import sys

import numpy as np

R_E = 6378137.0


def _en(lat, lon, lat0, lon0):
    return (math.radians(lon - lon0) * R_E * math.cos(math.radians(lat0)), math.radians(lat - lat0) * R_E)


def read_phases(path):
    """로그 하나 → 단계별 시간·mAh·구간 길이."""
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(path)
    pos, bat, msgs, cmds, parms = [], [], [], {}, {}
    while True:
        g = m.recv_match(type=["POS", "BAT", "MSG", "CMD", "PARM"])
        if g is None:
            break
        t = g.get_type()
        if t == "POS":
            pos.append((g.TimeUS * 1e-6, g.Lat, g.Lng, g.RelHomeAlt))
        elif t == "BAT" and getattr(g, "Inst", 0) == 0:
            bat.append((g.TimeUS * 1e-6, g.Volt, g.Curr, g.CurrTot))
        elif t == "MSG":
            msgs.append((g.TimeUS * 1e-6, g.Message))
        elif t == "CMD":
            cmds[g.CNum] = (g.CId, g.Lat, g.Lng, g.Alt, g.Prm2)
        elif t == "PARM":
            parms[g.Name] = g.Value
    pos, bat = np.array(pos), np.array(bat)
    ev = {}
    for ts, s in msgs:
        mm = re.match(r"Mission: (\d+) (\w+)", s)
        if mm:
            ev.setdefault(("start", int(mm.group(1))), ts)
        mm = re.match(r"Reached command #(\d+)", s)
        if mm:
            ev.setdefault(("reach", int(mm.group(1))), ts)

    def mah(t):
        return float(np.interp(t, bat[:, 0], bat[:, 3]))

    def amps(t0, t1):
        k = (bat[:, 0] >= t0) & (bat[:, 0] <= t1)
        return float(bat[k, 2].mean())

    speed = next(c[4] for n, c in sorted(cmds.items()) if c[0] == 178)
    wps = [(n, c) for n, c in sorted(cmds.items()) if c[0] == 16 and n > 0]
    lat0, lon0 = cmds[0][1], cmds[0][2]
    alt = wps[0][1][3]
    first_leg = min(n for n, _ in wps)
    t_to_end = ev[("start", first_leg)]
    # 이륙 = 이륙 완료 직전에 마지막으로 지면(0.3 m 미만)에 있던 때, 착륙 = RTL 이후 처음 지면에 닿은 때
    # (시동 후 지상 대기 중 기압 고도가 떠서 0.3 m 를 넘는 로그가 있어 '처음 0.3 m 초과' 로는 잡지 않는다)
    rtl_n0 = max(n for n, c in cmds.items() if c[0] == 20)
    gnd = pos[:, 3] < 0.3
    before = np.where(gnd & (pos[:, 0] < t_to_end))[0]
    t_up = pos[before[-1], 0]
    after = np.where(gnd & (pos[:, 0] > ev[("start", rtl_n0)] + 3.0))[0]
    t_dn = pos[after[0], 0] if len(after) else pos[-1, 0]
    legs = []
    prev = (0.0, 0.0)
    for n, c in wps:
        p = _en(c[1], c[2], lat0, lon0)
        L = math.dist(prev, p)
        t0, t1 = ev[("start", n)], ev[("reach", n)]
        hdg = (math.degrees(math.atan2(p[0] - prev[0], p[1] - prev[1])) + 360) % 360   # 진행 방향 (북 0°, 동 90°)
        legs.append(dict(n=n, L=round(L, 2), t=round(t1 - t0, 2), mah=round(mah(t1) - mah(t0), 1), amps=round(amps(t0, t1), 2),
                         hdg=round(hdg, 1)))
        prev = p
    rtl_n = max(n for n, c in cmds.items() if c[0] == 20)
    t_rtl = ev[("start", rtl_n)]
    # 시동 ~ 이륙 전 지상 (BAT 시작 이후 처음 전류가 크게 오른 때 ~ 이륙) 은 로그마다 달라 따로 본다
    ground_mah = mah(t_up) - bat[0, 3] + bat[-1, 3] - mah(t_dn)
    return dict(file=os.path.basename(path), alt=alt, speed=speed,
                takeoff=dict(t=round(t_to_end - t_up, 2), mah=round(mah(t_to_end) - mah(t_up), 1), amps=round(amps(t_up, t_to_end), 2)),
                legs=legs,
                rtl=dict(t=round(t_dn - t_rtl, 2), mah=round(mah(t_dn) - mah(t_rtl), 1), amps=round(amps(t_rtl, t_dn), 2),
                         dist_home=round(math.dist(prev, (0.0, 0.0)), 2)),
                air=dict(t=round(t_dn - t_up, 2), mah=round(mah(t_dn) - mah(t_up), 1)),
                total_mah=round(float(bat[-1, 3] - bat[0, 3]), 1), ground_mah=round(float(ground_mah), 1),
                volt0=round(float(bat[0, 1]), 2),
                params={k: parms.get(k) for k in ("WPNAV_ACCEL", "WP_ACC", "WPNAV_SPEED_UP", "WP_SPD_UP", "WPNAV_SPEED_DN", "WP_SPD_DN",
                                                  "LAND_SPEED", "LAND_SPD_MS", "LAND_SPEED_HIGH", "LAND_SPD_HIGH_MS", "LAND_ALT_LOW", "LAND_ALT_LOW_M",
                                                  "RTL_ALT", "RTL_ALT_M", "RTL_LOIT_TIME", "RTL_CLIMB_MIN", "WPNAV_RADIUS", "WP_RADIUS_M",
                                                  "WP_JERK", "WPNAV_JERK", "TKOFF_SLEW_TIME") if k in parms})


def fit(rows):
    """구간 시간 t = L/v + k_leg·v/a 꼴 대신, 짧은 구간이 목표 속도에 못 미치는 것을 담는 사다리꼴 모형의
    유효 가속도 a 와 구간당 추가 시간 c 를 맞춘다:  t = L/v + v/a + c  (L ≥ v²/a),  t = 2√(L/a) + c (짧은 구간)."""
    from scipy.optimize import least_squares
    L = np.array([g["L"] for r in rows for g in r["legs"]])
    v = np.array([r["speed"] for r in rows for g in r["legs"]])
    t = np.array([g["t"] for r in rows for g in r["legs"]])

    def model(x, L=L, v=v):
        a, c = x
        long_ = L >= v * v / a
        return np.where(long_, L / v + v / a, 2.0 * np.sqrt(L / a)) + c

    r = least_squares(lambda x: model(x) - t, [1.5, 0.5], bounds=([0.2, -2.0], [10.0, 5.0]))
    a, c = r.x
    res = model(r.x) - t
    # 전류: 단계별 평균 (mAh / s)
    rate = lambda key: float(sum(r[key]["mah"] for r in rows) / sum(r[key]["t"] for r in rows))  # noqa: E731
    leg_mah = sum(g["mah"] for r in rows for g in r["legs"]); leg_t = sum(g["t"] for r in rows for g in r["legs"])
    # 이륙 시간: t = c0 + h / v_up
    h = np.array([r["alt"] for r in rows]); tt = np.array([r["takeoff"]["t"] for r in rows])
    A = np.c_[np.ones_like(h), h]
    to_c = np.linalg.lstsq(A, tt, rcond=None)[0]
    tr = np.array([r["rtl"]["t"] for r in rows])
    rtl_c = np.linalg.lstsq(A, tr, rcond=None)[0]
    return dict(accel=float(a), leg_extra_s=float(c), leg_rmse_s=float(np.sqrt(np.mean(res ** 2))), leg_n=int(len(t)),
                takeoff_s=dict(c0=float(to_c[0]), per_m=float(to_c[1]), rmse=float(np.sqrt(np.mean((A @ to_c - tt) ** 2)))),
                rtl_s=dict(c0=float(rtl_c[0]), per_m=float(rtl_c[1]), rmse=float(np.sqrt(np.mean((A @ rtl_c - tr) ** 2)))),
                mah_per_s=dict(takeoff=rate("takeoff"), cruise=float(leg_mah / leg_t), rtl=rate("rtl"), air=rate("air")),
                ground_mah_mean=float(np.mean([r["ground_mah"] for r in rows])))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--out", default="results/field_x650_fit.json")
    a = ap.parse_args(argv)
    rows = []
    for f in sorted(glob.glob(os.path.join(a.root, "**", "*.BIN"), recursive=True)):
        try:
            rows.append(read_phases(f))
        except (KeyError, StopIteration, ValueError, IndexError) as ex:      # 미션이 없는 수동 비행 등
            print(f"건너뜀 {f}: {type(ex).__name__} {ex}", file=sys.stderr)
    if not rows:
        print("AUTO 미션 로그가 없습니다", file=sys.stderr)
        return 2
    out = dict(flights=rows, fit=fit(rows))
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(json.dumps(out["fit"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
