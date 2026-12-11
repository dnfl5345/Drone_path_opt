"""3차원 재생 페이지 만들기: results/hex_scene_1127.json + 현장 모드 예측 비행 → results/viewer3d/index.html

예측 비행: 활주로(가정) 안에서 현장 모드(가시성 그래프 + 육각형 후보 중 빠른 쪽)가 고른 경로를
11/27 로 맞춘 시간 모형으로 날린 위치 (고도 3·7·15 m, 속도 3·3·7 m/s = F08·F09 / F07 / F05 설정).
사용: PYTHONPATH=src python scripts/make_viewer3d.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_field_flight import sim_flight  # noqa: E402
from field_goseong_demo import HOME_PM, runway  # noqa: E402

from dpo import field as F  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def main():
    sc = json.load(open(os.path.join(ROOT, "results", "hex_scene_1127.json"), encoding="utf-8"))
    fr = F.Frame(*HOME_PM)
    rw, *_ = runway(fr)
    sims, chosen = {}, {}
    for alt, v in ((3, 3.0), (7, 3.0), (15, 7.0)):
        req = dict(F.EXAMPLE, max_speed_ms=v, altitude_m=float(alt), flyable_area=[list(fr.ll(*q)) for q in rw])
        r = F.plan(req)
        path = [fr.xy(*p) for p in r["path"]]
        t, x, y, z = sim_flight(path, float(alt), v)
        ll = [fr.ll(a, b) for a, b in zip(x, y)]
        sims[alt] = dict(t=[round(float(a), 1) for a in t[::2]], lat=[round(p[0], 8) for p in ll[::2]],
                         lon=[round(p[1], 8) for p in ll[::2]], alt=[round(float(a), 2) for a in z[::2]])
        chosen[alt] = dict(planner=r["planner"], time_s=r["time_s"], clearance=r["clearance"]["planned_min_m"], mah=r["battery"]["predicted_mah"])
    sc["sim"] = sims
    sc["sim_info"] = chosen
    h = open(os.path.join(ROOT, "scripts", "viewer3d_template.html"), encoding="utf-8").read()
    os.makedirs(os.path.join(ROOT, "results", "viewer3d"), exist_ok=True)
    out = os.path.join(ROOT, "results", "viewer3d", "index.html")
    open(out, "w", encoding="utf-8").write(h.replace("__SCENE__", json.dumps(sc, ensure_ascii=False)))
    print(json.dumps(chosen, ensure_ascii=False))
    print("저장", os.path.abspath(out))


if __name__ == "__main__":
    main()
