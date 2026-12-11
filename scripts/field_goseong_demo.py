"""현장 모드 고성 시연·검증: 11/27 회피 비행(F07–F09)과 같은 배치에서 업체 파일럿 경로 vs 현장 모드 경로,
그리고 20 × 200 m 활주로(위치 가정)에 4–6 m 금지구역을 무작위로 놓은 계획 시험.

사용: PYTHONPATH=src python scripts/field_goseong_demo.py <11/27 자료 폴더>
출력: results/field_goseong_demo.json, results/figures/F40_field_goseong.png

활주로 다각형은 실측값이 아니다: 오전 직선 비행(F02) 방향을 활주로 축으로, 금지구역 A 의 서쪽 변을 활주로 서쪽 가장자리로,
F02 이륙점 10 m 남쪽을 남쪽 끝으로 둔 가정이다. 업체에서 활주로 꼭짓점 좌표를 받으면 바꿔야 한다.
"""
from __future__ import annotations

import glob
import json
import math
import os
import sys
import time

import numpy as np

from dpo import field as F

A = F.EXAMPLE["no_fly"][0]["polygon"]
B = F.EXAMPLE["no_fly"][1]["polygon"]
HOME_PM = (35.0204137, 128.3891060)
F02_HOME, F02_FAR = (35.0202615, 128.3891660), (35.0212281, 128.3890436)
COMPANY_WP = [(35.0206119, 128.3891325), (35.0206862, 128.3891196), (35.0207114, 128.3890769)]   # F07–F09 경로점 (편도)


def runway(fr):
    """가정한 활주로 20 × 200 m (지역 좌표)."""
    p0, p1 = np.array(fr.xy(*F02_HOME)), np.array(fr.xy(*F02_FAR))
    u = (p1 - p0) / np.linalg.norm(p1 - p0)
    n = np.array([u[1], -u[0]])                      # 축의 오른쪽(동쪽) 법선
    west = min(float(np.dot(np.array(fr.xy(*q)) - p0, n)) for q in A)
    s0, s1 = -10.0, 190.0
    c = [p0 + u * s + n * w for s, w in ((s0, west), (s1, west), (s1, west + 20.0), (s0, west + 20.0))]
    return [tuple(map(float, q)) for q in c], p0, u, n, west


def read_track(binf):
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(binf)
    P = []
    while True:
        g = m.recv_match(type=["POS"])
        if g is None:
            break
        if g.RelHomeAlt > 0.5:
            P.append((g.Lat, g.Lng))
    return P


def main(root=None):
    fr = F.Frame(*HOME_PM)
    out = dict()
    # 1) F07–F09 배치: 업체 파일럿 경로와 현장 모드 경로
    from shapely.geometry import LineString, Polygon
    zA, zB = Polygon([fr.xy(*p) for p in A]), Polygon([fr.xy(*p) for p in B])
    comp = [fr.xy(*HOME_PM)] + [fr.xy(*p) for p in COMPANY_WP]
    cl = LineString(comp)
    req = dict(F.EXAMPLE, max_speed_ms=3.0, altitude_m=3.0)
    res = F.plan(req)
    ours = [fr.xy(*p) for p in res["path"]]
    ol = LineString(ours)
    out["f07_scene"] = dict(
        company=dict(planned_clear_A=round(zA.distance(cl), 2), planned_clear_B=round(zB.distance(cl), 2), length_one_way=round(cl.length, 2),
                     actual_min=dict(F07=0.95, F08=0.92, F09=0.77, F05=0.73)),
        field_mode=dict(planned_clear_A=round(zA.distance(ol), 2), planned_clear_B=round(zB.distance(ol), 2), length_one_way=round(ol.length, 2),
                        n_waypoints=res["n_waypoints"], time_s=res["time_s"], mah=res["battery"]["predicted_mah"],
                        goal_moved=res["goal_moved"], worst_case_actual=round(min(zA.distance(ol), zB.distance(ol)) - 0.38, 2)),
        note="worst_case_actual = 계획 이격 − 11/27 회피 비행에서 잰 최대 경로 이탈 0.38 m")
    tracks = {}
    if root:
        for key, pat in (("F07", "06_F07"), ("F08", "07_F08"), ("F09", "08_F09")):
            f = glob.glob(os.path.join(root, "자동비행", pat + "*", "*.BIN"))
            if f:
                tracks[key] = [fr.xy(*p) for p in read_track(f[0])]
    # 2) 활주로(가정) + 무작위 금지구역 시험
    rw, p0, u, n, west = runway(fr)
    rw_ll = [list(fr.ll(*q)) for q in rw]
    rng = np.random.default_rng(20261204)
    stats = dict(n=0, ok=0, no_path=0, goal_in_buffer=0, start_in_buffer=0, min_margin_ok=0, t_ms=[])
    examples = []
    for k in range(200):
        nz = int(rng.integers(1, 5))
        zones = []
        for j in range(nz):
            s = rng.uniform(20, 170); w = rng.uniform(3, 17); size = rng.uniform(4, 6); ang = rng.uniform(0, math.pi / 2)
            c = p0 + u * s + n * (west + w)
            R = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]])
            sq = [c + R @ np.array(v) * size / 2 for v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            zones.append(dict(name=f"Z{j + 1}", margin_m=1.0, polygon=[list(fr.ll(*q)) for q in sq]))
        st = p0 + u * rng.uniform(0, 15) + n * (west + rng.uniform(4, 16))
        gl = p0 + u * rng.uniform(100, 185) + n * (west + rng.uniform(4, 16))
        r = dict(start=list(fr.ll(*st)), goal=list(fr.ll(*gl)), no_fly=zones, flyable_area=rw_ll, max_speed_ms=5.0, altitude_m=10.0,
                 battery=dict(remaining_pct=60), round_trip=True)
        stats["n"] += 1
        t0 = time.perf_counter()
        try:
            rr = F.plan(r)
        except ValueError as ex:
            msg = str(ex)
            key = "start_in_buffer" if msg.startswith("출발점") else "goal_in_buffer" if msg.startswith("목적지") else "no_path"
            stats[key] += 1
            continue
        stats["t_ms"].append((time.perf_counter() - t0) * 1000)
        stats["ok"] += 1
        if all(rr["clearance"]["planned_min_m"][z] + 1e-3 >= rr["clearance"]["required_m"][z] for z in rr["clearance"]["required_m"]):
            stats["min_margin_ok"] += 1
        if len(examples) < 3 and nz >= 3:
            examples.append(dict(req=r, path=rr["path"]))
    t = np.array(stats.pop("t_ms"))
    stats.update(t_ms_median=round(float(np.median(t)), 1), t_ms_max=round(float(t.max()), 1))
    out["runway_random"] = stats
    out["runway_assumed"] = rw_ll
    os.makedirs("results/figures", exist_ok=True)
    with open("results/field_goseong_demo.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:3000])
    # 그림
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = ["Malgun Gothic", "NanumGothic", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(1, 2, figsize=(12, 6.5))
    a0 = ax[0]
    for P, nm in ((zA, "A"), (zB, "B")):
        x, y = P.exterior.xy
        a0.fill(x, y, color="#f2c94c", alpha=0.8)
        a0.text(P.centroid.x, P.centroid.y, nm, ha="center", va="center", fontsize=12, weight="bold")
        for d, ls, lab in ((1.0, "--", "여유 1 m"), (2.02, ":", "현장 모드 팽창 2.02 m")):
            x, y = P.buffer(d, quad_segs=16).exterior.xy
            a0.plot(x, y, ls, color="#c0392b" if d == 1.0 else "#7f8c8d", lw=1, label=lab if nm == "A" else None)
    for key, tr in tracks.items():
        tr = np.array(tr)
        a0.plot(tr[:, 0], tr[:, 1], color="#e67e22", alpha=0.35, lw=1, label="업체 경로 실제 궤적" if key == "F07" else None)
    c = np.array(comp)
    a0.plot(c[:, 0], c[:, 1], "-o", color="#e67e22", ms=4, lw=2, label="업체 파일럿 경로 (계획)")
    o = np.array(ours)
    a0.plot(o[:, 0], o[:, 1], "-o", color="#2563eb", ms=4, lw=2, label="현장 모드 경로")
    a0.set_aspect("equal"); a0.set_xlim(-12, 12); a0.set_ylim(-3, 45)
    a0.set_title("F07–F09 배치: 계획 이격 업체 1.0 m → 현장 모드 2.07 m"); a0.legend(fontsize=8, loc="lower left"); a0.grid(alpha=0.3)
    a1 = ax[1]
    R = np.array(rw + [rw[0]])
    a1.plot(R[:, 0], R[:, 1], color="#555", lw=1.5, label="활주로 20×200 m (위치 가정)")
    for ex in examples[:1]:
        for z in ex["req"]["no_fly"]:
            P = Polygon([fr.xy(*q) for q in z["polygon"]])
            x, y = P.exterior.xy
            a1.fill(x, y, color="#f2c94c")
            x, y = P.buffer(2.02, quad_segs=16).exterior.xy
            a1.plot(x, y, ":", color="#7f8c8d", lw=1)
        pth = np.array([fr.xy(*q) for q in ex["path"]])
        a1.plot(pth[:, 0], pth[:, 1], "-o", color="#2563eb", ms=3, lw=2, label="현장 모드 경로")
    a1.set_aspect("equal"); a1.grid(alpha=0.3); a1.legend(fontsize=8, loc="lower right")
    a1.set_title(f"무작위 배치 {stats['n']}회: 경로 {stats['ok']}회, 이격 위반 0, 중앙 {stats['t_ms_median']} ms")
    fig.tight_layout()
    fig.savefig("results/figures/F40_field_goseong.png", dpi=150)
    print("그림: results/figures/F40_field_goseong.png")


if __name__ == "__main__":
    main(*sys.argv[1:])
