"""11/27 고성 비행 로그(.BIN) → 2 Hz 궤적·자세·전력 표 (바람 분석·3차원 재생에 쓴다).

사용: python scripts/x650_tracks.py "<11/27 자료 폴더>"  → results/x650_1127_tracks.json
"""
from __future__ import annotations

import glob
import json
import math
import os
import sys

import numpy as np

HZ = 2.0


def read(path):
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(path)
    P, A, B, G, M = [], [], [], [], []
    while True:
        x = m.recv_match(type=["POS", "ATT", "BAT", "GPS", "MODE"], blocking=False)
        if x is None:
            break
        t = x.get_type()
        ts = x.TimeUS * 1e-6
        if t == "POS":
            P.append((ts, x.Lat, x.Lng, x.RelHomeAlt))
        elif t == "ATT":
            A.append((ts, x.Roll, x.Pitch, x.Yaw))
        elif t == "BAT" and getattr(x, "Inst", 0) == 0:
            B.append((ts, x.Volt, x.Curr, x.CurrTot))
        elif t == "GPS" and getattr(x, "I", 0) == 0:
            c = math.radians(x.GCrs)
            G.append((ts, x.Spd * math.cos(c), x.Spd * math.sin(c), -x.VZ, x.Status, x.GMS, x.GWk))
        elif t == "MODE":
            M.append((ts, int(x.ModeNum)))
    P, A, B, G = (np.array(v, float) for v in (P, A, B, G))
    t0, t1 = max(P[0, 0], A[0, 0], B[0, 0], G[0, 0]), min(P[-1, 0], A[-1, 0], B[-1, 0], G[-1, 0])
    t = np.arange(t0, t1, 1.0 / HZ)
    it = lambda arr, k: np.interp(t, arr[:, 0], arr[:, k])  # noqa: E731
    yaw = np.degrees(np.unwrap(np.radians(A[:, 3])))
    mode = np.zeros(len(t), int)
    for ts, mn in M:
        mode[t >= ts] = mn
    # GPS 주·초 → 실제 시각 (UTC, 윤초 18 s)
    g = G[len(G) // 2]
    utc0 = 315964800 + g[6] * 604800 + g[5] * 1e-3 - 18 - g[0]
    gst = np.round(np.interp(t, G[:, 0], G[:, 4])).astype(int)
    return dict(file=os.path.basename(path), t=(t - t0).tolist(), utc=(t + utc0).tolist(),
                lat=it(P, 1).tolist(), lon=it(P, 2).tolist(), alt=it(P, 3).tolist(),
                roll=it(A, 1).tolist(), pitch=it(A, 2).tolist(), yaw=(np.interp(t, A[:, 0], yaw) % 360).tolist(),
                volt=it(B, 1).tolist(), curr=it(B, 2).tolist(), mah=it(B, 3).tolist(),
                vn=it(G, 1).tolist(), ve=it(G, 2).tolist(), vz=it(G, 3).tolist(), gps=gst.tolist(), mode=mode.tolist())


def main(root):
    out = []
    for f in sorted(glob.glob(os.path.join(root, "**", "*.BIN"), recursive=True)):
        r = read(f)
        r["folder"] = os.path.basename(os.path.dirname(f))
        r["flight"] = r["folder"].split("_")[1] if r["folder"][:2].isdigit() else r["folder"].split("_")[0]
        out.append(r)
        print(r["flight"], r["file"], f"{len(r['t'])} 점", f"{r['t'][-1]:.0f} s")
    here = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(here, "..", "results", "x650_1127_tracks.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    print("저장", os.path.abspath(p))


if __name__ == "__main__":
    main(sys.argv[1])
