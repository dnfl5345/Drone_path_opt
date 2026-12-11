"""현장 모드 경로의 예측 비행 (11/27 로 맞춘 X650 시간 모형): 이륙 → 왕복 → RTL 하강 위치를 0.1 s 간격으로.

3차원 재생 페이지(scripts/make_viewer3d.py)에서 실제 궤적과 나란히 보여 줄 때 쓴다.
"""
import math

import numpy as np

from dpo import field as F


def sim_flight(path, alt, v, m=F.X650_FIELD):
    """현장 모드 경로를 11/27 시간 모형으로 '날린' 위치 (이륙 → 왕복 → RTL 하강). 반환: t, x, y, z (0.1 s)."""
    full = path + path[-2::-1]
    seq = []
    t_to = m["takeoff_c0"] + m["takeoff_per_m"] * alt
    for t in np.arange(0, t_to, 0.1):
        seq.append((full[0][0], full[0][1], alt * min(1.0, t / t_to)))
    for a, b in zip(full[:-1], full[1:]):
        L = math.dist(a, b)
        T = F.leg_time(L, v, m)
        acc = m["accel"]
        for t in np.arange(0, T, 0.1):
            # 사다리꼴 속도 (시간 T 에 맞춤): 진행 비율 s(t)
            tr = min(v / acc, T / 2)
            vmax = L / (T - tr) if T > tr else v
            if t < tr:
                s = 0.5 * vmax / tr * t * t
            elif t < T - tr:
                s = 0.5 * vmax * tr + vmax * (t - tr)
            else:
                s = L - 0.5 * vmax / tr * (T - t) ** 2
            f = min(1.0, max(0.0, s / L)) if L > 0 else 1.0
            seq.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]), alt))
    t_rtl = m["rtl_c0"]
    for t in np.arange(0, t_rtl, 0.1):
        seq.append((full[-1][0], full[-1][1], alt))
    z = alt
    while z > 0:
        z -= (m["spd_dn"] if z > m["land_alt_low"] else m["land_spd"]) * 0.1
        seq.append((full[-1][0], full[-1][1], max(0.0, z)))
    s = np.array(seq)
    return np.arange(len(s)) * 0.1, s[:, 0], s[:, 1], s[:, 2]
