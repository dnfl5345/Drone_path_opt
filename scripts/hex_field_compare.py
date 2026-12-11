"""육각형 격자 방식을 고성 현장 모드에 적용: 경로 탐색 비교와 실비행 궤적 점검.

1) 경로: 현장 모드(가시성 그래프, 연속 좌표) vs 육각형 A* (셀 0.5·1·2 m, 그대로 / 펴기)
   - 육각형은 '셀 전체가 금지 여유 밖이고 비행 가능 구역 안' 인 셀만 지나간다 → 이웃 중심을 잇는 선분이 두 셀 안에 있어
     펴기 전 경로도 여유가 보장된다. 펴기(smooth)는 연속 좌표의 같은 검사(seg_ok)를 쓴다.
   - 11/27 F07–F09 배치, 활주로(가정) 무작위 200 배치 (field_goseong_demo.py 와 같은 생성기·시드)
2) 실비행: 11/27 회피 비행 궤적
   - 육각형 지오펜스: 금지구역 + 여유 1 m 를 덮는 셀(겹침) → 다각형 → 구멍 제거. 실제 궤적이 들어간 시간.
   - 육각형 회랑 예약: 계획 경로에서 (경로 이탈 + 기체 반경) 안의 셀을 예약. 실제 궤적이 예약 셀 밖으로 나간 비율.
3) 3차원 재생용 자료 → results/hex_scene_1127.json

사용: PYTHONPATH=src python scripts/hex_field_compare.py → results/hex_field_compare.json, 그림 F43
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from field_goseong_demo import A, B, COMPANY_WP, HOME_PM, runway  # noqa: E402

from dpo import field as F  # noqa: E402
from dpo.hexgrid import HexGrid, astar, smooth  # noqa: E402

SIZES = (0.5, 1.0, 2.0)
RES = "results"


def plan_hex(req, size, do_smooth=True):
    """육각형 A* 현장 계획. 반환: dict(path 지역 xy, cells, n_cells_free, t_ms) 또는 예외(ValueError)."""
    from shapely import prepare
    from shapely.geometry import Point, box
    t0 = time.perf_counter()
    r = F.parse_request(req)
    zp, keep, keepout, fly, _ = F._geometry(r)
    point_ok, seg_ok = F._free_checker(keepout, fly)
    S, G = (0.0, 0.0), r.frame.xy(*r.goal)
    if not point_ok(G):
        q = F._nearest_free(G, keepout, fly)
        if q is None or not r.snap_goal:
            raise ValueError("목적지가 여유 안")
        G = q
    grid = HexGrid(size, origin=S)
    if fly is not None:
        bnd = fly.bounds
    else:
        xs = [S[0], G[0]] + [c[0] for P in zp for c in P.exterior.coords]
        ys = [S[1], G[1]] + [c[1] for P in zp for c in P.exterior.coords]
        bnd = (min(xs) - 20, min(ys) - 20, max(xs) + 20, max(ys) + 20)
    if keepout is not None:
        prepare(keepout)
    if fly is not None:
        prepare(fly)
    free = set()
    for c in grid.cells_in_bounds(bnd):
        hp = grid.polygon(c)
        if keepout is not None and keepout.intersects(hp):
            continue
        if fly is not None and not fly.covers(hp):
            continue
        free.add(c)

    def attach(p):
        """p 에서 보이는 가장 가까운 자유 셀."""
        c0 = grid.cell(p)
        best = None
        for c in sorted(grid.cells_in_bounds(box(p[0] - 3 * size, p[1] - 3 * size, p[0] + 3 * size, p[1] + 3 * size).bounds),
                        key=lambda c: math.dist(grid.center(c), p)):
            if c in free and seg_ok(p, grid.center(c)):
                best = c
                break
        return best if best is not None else (c0 if c0 in free else None)
    cs, cg = attach(S), attach(G)
    if cs is None or cg is None:
        raise ValueError("출발·목적지 주변에 자유 셀이 없습니다")
    cells = astar(grid, free, cs, cg)
    if cells is None:
        raise ValueError("육각형 경로 없음")
    pts = [S] + [grid.center(c) for c in cells] + [G]
    # 같은 방향으로 이어지는 중심은 하나의 구간 (경로점 수 = 방향이 바뀌는 곳)
    raw = [pts[0]]
    for a, b, c in zip(pts[:-2], pts[1:-1], pts[2:]):
        d1 = (b[0] - a[0], b[1] - a[1])
        d2 = (c[0] - b[0], c[1] - b[1])
        if abs(d1[0] * d2[1] - d1[1] * d2[0]) > 1e-9 or d1[0] * d2[0] + d1[1] * d2[1] < 0:
            raw.append(b)
    raw.append(pts[-1])
    path = smooth(raw, seg_ok) if do_smooth else raw
    ok_all = all(seg_ok(a, b) for a, b in zip(path[:-1], path[1:]))
    return dict(path=path, cells=cells, n_free=len(free), t_ms=(time.perf_counter() - t0) * 1000, seg_ok=ok_all, grid=grid,
                zp=zp, need=[z.margin + r.tracking + r.radius for z in r.zones], r=r)


def metrics(path, zp, need, speed, alt):
    from shapely.geometry import LineString
    L = LineString(path)
    legs = [math.dist(a, b) for a, b in zip(path[:-1], path[1:])]
    full = legs + legs[::-1]
    pr = F.predict(full, alt, speed, end="rtl")
    clear = [P.distance(L) for P in zp]
    return dict(length=float(L.length), n_wp=len(path) - 1, time_s=float(pr["airborne_s"]), mah=float(pr["mah_total"]),
                min_leg=float(min(legs)) if legs else 0.0,
                clear_ok=bool(all(c + 1e-3 >= n for c, n in zip(clear, need))), clear_min=float(min(clear)) if clear else None)


def scene_f07():
    fr0 = F.Frame(*HOME_PM)
    rw, *_ = runway(fr0)
    req = dict(F.EXAMPLE, max_speed_ms=3.0, altitude_m=3.0, flyable_area=[list(fr0.ll(*q)) for q in rw], hex_hybrid=False)   # 활주로(가정) 안에서만
    vis = F.plan(req)
    fr = F.Frame(*req["start"])
    r = F.parse_request(req)
    zp = [__import__("shapely.geometry", fromlist=["Polygon"]).Polygon(z.poly) for z in r.zones]
    need = [z.margin + r.tracking + r.radius for z in r.zones]
    out = dict(visibility=dict(**metrics([fr.xy(*p) for p in vis["path"]], zp, need, 3.0, 3.0), t_ms=None))
    t0 = time.perf_counter()
    F.plan(req)
    out["visibility"]["t_ms"] = (time.perf_counter() - t0) * 1000
    comp = [(0.0, 0.0)] + [fr.xy(*p) for p in COMPANY_WP]
    out["company"] = metrics(comp, zp, [1.0, 1.0], 3.0, 3.0)
    paths = dict(visibility=[fr.xy(*p) for p in vis["path"]], company=comp)
    for s in SIZES:
        for sm in (False, True):
            k = f"hex{s:g}{'_smooth' if sm else ''}"
            try:
                h = plan_hex(req, s, sm)
            except ValueError as ex:
                out[k] = dict(fail=str(ex))
                continue
            out[k] = dict(**metrics(h["path"], zp, need, 3.0, 3.0), t_ms=h["t_ms"], n_free=h["n_free"])
            paths[k] = h["path"]
    sm_ok = [k for k in out if k.endswith("_smooth") and "fail" not in out[k]]
    best = min(sm_ok, key=lambda k: out[k]["time_s"])
    paths["hex_best"] = paths[best]
    out["hex_best"] = best
    return out, paths, req


def random_runway(n=200):
    fr = F.Frame(*HOME_PM)
    rw, p0, u, nn, west = runway(fr)
    rw_ll = [list(fr.ll(*q)) for q in rw]
    rng = np.random.default_rng(20261204)
    methods = ["visibility"] + [f"hex{s:g}{suf}" for s in SIZES for suf in ("", "_smooth")]
    R = {m: dict(ok=0, fail=0, clear_viol=0, len_ratio=[], time_ratio=[], n_wp=[], t_ms=[]) for m in methods}
    n_valid = 0
    for k in range(n):
        nz = int(rng.integers(1, 5))
        zones = []
        for j in range(nz):
            s = rng.uniform(20, 170); w = rng.uniform(3, 17); size = rng.uniform(4, 6); ang = rng.uniform(0, math.pi / 2)
            c = p0 + u * s + nn * (west + w)
            Rm = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]])
            sq = [c + Rm @ np.array(v) * size / 2 for v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            zones.append(dict(name=f"Z{j + 1}", margin_m=1.0, polygon=[list(fr.ll(*q)) for q in sq]))
        st = p0 + u * rng.uniform(0, 15) + nn * (west + rng.uniform(4, 16))
        gl = p0 + u * rng.uniform(100, 185) + nn * (west + rng.uniform(4, 16))
        req = dict(start=list(fr.ll(*st)), goal=list(fr.ll(*gl)), no_fly=zones, flyable_area=rw_ll, max_speed_ms=5.0, altitude_m=10.0,
                   battery=dict(remaining_pct=60), round_trip=True, hex_hybrid=False)
        try:
            t0 = time.perf_counter()
            v = F.plan(req)
            tv = (time.perf_counter() - t0) * 1000
        except ValueError:
            continue                           # 출발·목적지가 여유 안 (두 방식 공통) → 제외
        n_valid += 1
        r = F.parse_request(req)
        from shapely.geometry import Polygon
        zp = [Polygon(z.poly) for z in r.zones]
        need = [z.margin + r.tracking + r.radius for z in r.zones]
        vf = r.frame
        mv = metrics([vf.xy(*p) for p in v["path"]], zp, need, 5.0, 10.0)
        R["visibility"]["ok"] += 1
        R["visibility"]["len_ratio"].append(1.0)
        R["visibility"]["time_ratio"].append(1.0)
        R["visibility"]["n_wp"].append(mv["n_wp"])
        R["visibility"]["t_ms"].append(tv)
        R["visibility"]["clear_viol"] += int(not mv["clear_ok"])
        for s in SIZES:
            for sm in (False, True):
                key = f"hex{s:g}{'_smooth' if sm else ''}"
                try:
                    h = plan_hex(req, s, sm)
                except ValueError:
                    R[key]["fail"] += 1
                    continue
                mh = metrics(h["path"], zp, need, 5.0, 10.0)
                R[key]["ok"] += 1
                R[key]["clear_viol"] += int(not mh["clear_ok"])
                R[key]["len_ratio"].append(mh["length"] / mv["length"])
                R[key]["time_ratio"].append(mh["time_s"] / mv["time_s"])
                R[key]["n_wp"].append(mh["n_wp"])
                R[key]["t_ms"].append(h["t_ms"])
    out = dict(n_valid=n_valid)
    for m, d in R.items():
        out[m] = dict(ok=d["ok"], fail=d["fail"], clear_viol=d["clear_viol"],
                      len_ratio_median=float(np.median(d["len_ratio"])) if d["len_ratio"] else None,
                      len_ratio_p95=float(np.percentile(d["len_ratio"], 95)) if d["len_ratio"] else None,
                      time_ratio_median=float(np.median(d["time_ratio"])) if d["time_ratio"] else None,
                      n_wp_median=float(np.median(d["n_wp"])) if d["n_wp"] else None,
                      t_ms_median=float(np.median(d["t_ms"])) if d["t_ms"] else None,
                      t_ms_max=float(np.max(d["t_ms"])) if d["t_ms"] else None)
    return out


def real_flight(paths, req):
    """11/27 회피 비행 궤적: 육각형 지오펜스와 회랑 예약."""
    from shapely import prepare
    from shapely.geometry import LineString, Point, Polygon
    T = {r["flight"]: r for r in json.load(open(os.path.join(RES, "x650_1127_tracks.json"), encoding="utf-8"))}
    fr = F.Frame(*HOME_PM)
    zA, zB = Polygon([fr.xy(*p) for p in A]), Polygon([fr.xy(*p) for p in B])
    out = dict(fence={}, corridor={})
    comp = LineString(paths["company"])
    for s in SIZES:
        g = HexGrid(s, origin=(0.0, 0.0))
        cells = set()
        for P in (zA, zB):
            cells |= g.cells_of(P.buffer(1.0, quad_segs=16), "any")
        fence = g.cells_to_polygon(cells, fill_holes=True)
        exact = zA.buffer(1.0, quad_segs=16).union(zB.buffer(1.0, quad_segs=16))
        prepare(fence)
        prepare(exact)
        fo = dict(cells=len(cells), area_hex=float(fence.area), area_exact=float(exact.area),
                  over_pct=float(100 * (fence.area / exact.area - 1)),
                  n_vertices=int(sum(len(p.exterior.coords) - 1 for p in ([fence] if fence.geom_type == "Polygon" else fence.geoms))),
                  flights={})
        # 회랑 예약: 업체 계획 경로 (F07–F09) 에서 경로 이탈 0.5 + 기체 반경 0.52 안의 셀
        corr_cells = g.cells_of(comp.buffer(F.X650_FIELD["tracking_m"] + F.X650_FIELD["radius_m"]), "any")
        corr = g.cells_to_polygon(corr_cells, fill_holes=True)
        prepare(corr)
        co = dict(cells=len(corr_cells), area=float(corr.area), flights={})
        for f in ("F05", "F07", "F08", "F09"):
            r = T[f]
            pts = [(fr.xy(la, lo), z, m) for la, lo, z, m in zip(r["lat"], r["lon"], r["alt"], r["mode"])]
            air = [p for p, z, m in pts if z > 1.0 and m == 3]
            dt = 1.0 / 2.0
            in_fence = sum(fence.covers(Point(p)) for p in air) * dt
            in_exact = sum(exact.covers(Point(p)) for p in air) * dt
            fo["flights"][f] = dict(s_in_hex_fence=in_fence, s_in_exact_buffer=in_exact)
            if f != "F05":                        # F05 는 경로가 달라 업체 F07–F09 경로로 예약하지 않는다
                # 출발·귀환 상승·하강 구간 제외: 계획 경로의 수평 범위 안에서만
                outside = sum(not corr.covers(Point(p)) for p in air)
                dev = max(comp.distance(Point(p)) for p in air)
                co["flights"][f] = dict(points=len(air), outside=int(outside), outside_pct=float(100 * outside / max(1, len(air))),
                                        max_dev=float(dev))
        out["fence"][f"{s:g}"] = fo
        out["corridor"][f"{s:g}"] = co
    return out


def scene_json(paths, req, rf):
    """3차원 재생용: 위경도·고도·시각."""
    fr = F.Frame(*HOME_PM)
    T = {r["flight"]: r for r in json.load(open(os.path.join(RES, "x650_1127_tracks.json"), encoding="utf-8"))}
    W = {x["flight"]: x for x in json.load(open(os.path.join(RES, "wind_x650_1127.json"), encoding="utf-8"))["flights"]}
    rw, *_ = runway(fr)
    g = HexGrid(1.0, origin=(0.0, 0.0))
    from shapely.geometry import Polygon
    zA, zB = Polygon([fr.xy(*p) for p in A]), Polygon([fr.xy(*p) for p in B])
    fence_cells = set()
    for P in (zA, zB):
        fence_cells |= g.cells_of(P.buffer(1.0 + 0.5 + 0.52, quad_segs=16), "any")
    hp = paths["hex_best"]
    tracks = {}
    for f, r in T.items():
        k = [i for i, z in enumerate(r["alt"]) if z > 0.3]
        if not k:
            continue
        i0, i1 = max(0, k[0] - 4), min(len(r["t"]), k[-1] + 4)
        tracks[f] = dict(t=[round(x - r["t"][i0], 2) for x in r["t"][i0:i1]], lat=[round(x, 8) for x in r["lat"][i0:i1]],
                         lon=[round(x, 8) for x in r["lon"][i0:i1]], alt=[round(max(0.0, x), 2) for x in r["alt"][i0:i1]],
                         curr=[round(x, 1) for x in r["curr"][i0:i1]], mah=[round(x - r["mah"][i0], 1) for x in r["mah"][i0:i1]],
                         kst=r["folder"].split("_")[2] if r["folder"][:2].isdigit() else r["folder"].split("_")[1],
                         wind=W.get(f))
    ll = lambda pts: [list(fr.ll(*p)) for p in pts]  # noqa: E731
    sc = dict(home=list(HOME_PM), zones=dict(A=[list(p) for p in A], B=[list(p) for p in B]), runway=ll(rw),
              plans=dict(company=ll(paths["company"]), visibility=ll(paths["visibility"]), hex=ll(hp)),
              hex_cells=[ll(g.corners(c)) for c in sorted(fence_cells)], tracks=tracks)
    json.dump(sc, open(os.path.join(RES, "hex_scene_1127.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return sc


def fig(sc_paths, f07, rnd, rf):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import Polygon
    plt.rcParams.update({"font.family": ["Malgun Gothic", "DejaVu Sans"], "axes.unicode_minus": False})
    fr = F.Frame(*HOME_PM)
    zA, zB = Polygon([fr.xy(*p) for p in A]), Polygon([fr.xy(*p) for p in B])
    fg, ax = plt.subplots(1, 3, figsize=(15, 6), dpi=130)
    # (1) 그림의 파이프라인: 셀 → 외곽 셀 → 다각형 → 구멍 제거
    g = HexGrid(1.0, origin=(0.0, 0.0))
    cells = set()
    for P in (zA, zB):
        cells |= g.cells_of(P.buffer(1.0 + 0.5 + 0.52, quad_segs=16), "any")
    for c in cells:
        x, y = zip(*(g.corners(c) + [g.corners(c)[0]]))
        ax[0].fill(x, y, color="#B39DDB", alpha=0.45, ec="#5E35B1", lw=0.6)
    poly = g.cells_to_polygon(cells, fill_holes=True)
    for p in ([poly] if poly.geom_type == "Polygon" else poly.geoms):
        x, y = p.exterior.xy
        ax[0].plot(x, y, color="#2E7D32", lw=2)
    for P in (zA, zB):
        x, y = P.exterior.xy
        ax[0].fill(x, y, color="#C62828", alpha=0.6)
        x, y = P.buffer(2.02, quad_segs=16).exterior.xy
        ax[0].plot(x, y, color="#C62828", ls="--", lw=0.8)
    ax[0].set_aspect("equal")
    ax[0].set_title("육각형 셀(1 m) → 다각형 → 구멍 제거\n(빨강 점선: 정확한 여유 2.02 m, 초록: 육각형 지오펜스)", fontsize=9)
    # (2) F07 배치 경로
    for P in (zA, zB):
        x, y = P.exterior.xy
        ax[1].fill(x, y, color="#C62828", alpha=0.6)
        x, y = P.buffer(2.02, quad_segs=16).exterior.xy
        ax[1].plot(x, y, color="#C62828", ls="--", lw=0.8)
    hb = f07["hex_best"]
    hs = hb.replace("hex", "").replace("_smooth", "")
    sty = {"company": ("#757575", "업체 (여유 1 m 선 위)"), "visibility": ("#1B6CA8", "현장 모드 (가시성 그래프)"),
           hb.replace("_smooth", ""): ("#B39DDB", f"육각형 {hs} m (그대로)"), hb: ("#5E35B1", f"육각형 {hs} m + 펴기")}
    for k, (c, lab) in sty.items():
        if k not in sc_paths:
            continue
        x, y = zip(*sc_paths[k])
        ax[1].plot(x, y, "-o", color=c, ms=3, lw=1.6 if k != "hex1" else 1.0, label=f"{lab}: {f07[k]['length']:.1f} m · 경로점 {f07[k]['n_wp']}")
    T = {r["flight"]: r for r in json.load(open(os.path.join(RES, "x650_1127_tracks.json"), encoding="utf-8"))}
    for f in ("F07", "F08", "F09"):
        r = T[f]
        xy = [fr.xy(la, lo) for la, lo, z in zip(r["lat"], r["lon"], r["alt"]) if z > 1.0]
        x, y = zip(*xy)
        ax[1].plot(x, y, color="#FB8C00", lw=0.6, alpha=0.8)
    ax[1].plot([], [], color="#FB8C00", lw=0.8, label="실제 궤적 F07–F09")
    ax[1].set_aspect("equal")
    ax[1].set_xlim(-12, 12)
    ax[1].set_ylim(-3, 40)
    ax[1].legend(fontsize=7, loc="lower left")
    ax[1].set_title("11/27 F07–F09 배치 (활주로 안, 3 m/s · 3 m)", fontsize=9)
    x, y = zip(*(runway(fr)[0] + [runway(fr)[0][0]]))
    ax[1].plot(x, y, color="#9E9E9E", lw=0.8)
    # (3) 무작위 활주로 배치: 길이 비, 경로점 수, 계산 시간
    keys = ["visibility"] + [f"hex{s:g}{suf}" for s in SIZES for suf in ("", "_smooth")]
    lab = ["가시성"] + [f"육각 {s:g} m{' 펴기' if suf else ''}" for s in SIZES for suf in ("", "_smooth")]
    lr = [rnd[k]["len_ratio_median"] or 0 for k in keys]
    wp = [rnd[k]["n_wp_median"] or 0 for k in keys]
    y = np.arange(len(keys))
    ax[2].barh(y, [100 * (v - 1) for v in lr], color=["#1B6CA8"] + ["#B39DDB", "#5E35B1"] * len(SIZES))
    for yi, k, w in zip(y, keys, wp):
        d = rnd[k]
        ax[2].text(max(0.2, 100 * ((d["len_ratio_median"] or 1) - 1)) + 0.3, yi,
                   f"경로점 {w:.0f} · {d['t_ms_median']:.0f} ms · 성공 {d['ok']}/{rnd['n_valid']}", va="center", fontsize=7)
    ax[2].set_yticks(y, lab, fontsize=8)
    ax[2].invert_yaxis()
    ax[2].set_xlabel("가시성 그래프 대비 경로 길이 (중앙값) [%]")
    ax[2].set_xlim(0, max(100 * (v - 1) for v in lr) * 1.9 + 1)
    ax[2].set_title(f"활주로(가정) 무작위 {rnd['n_valid']}배치, 5 m/s", fontsize=9)
    fg.tight_layout()
    p = os.path.join(RES, "figures", "F43_hex_field.png")
    fg.savefig(p)
    print("그림", os.path.abspath(p))


def main():
    f07, paths, req = scene_f07()
    rnd = random_runway()
    rf = real_flight(paths, req)
    scene_json(paths, req, rf)
    out = dict(f07_scene=f07, runway_random=rnd, real_flight=rf)
    json.dump(out, open(os.path.join(RES, "hex_field_compare.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for k, v in f07.items():
        if not isinstance(v, dict) or "fail" in v:
            print("F07", k, v)
            continue
        print(f"F07 {k:14s} 길이 {v['length']:5.1f} m 경로점 {v['n_wp']:2d} 최단구간 {v['min_leg']:4.1f} m 왕복 {v['time_s']:5.1f} s {v['mah']:5.1f} mAh "
              f"여유 {'OK' if v['clear_ok'] else '위반'} ({v['clear_min']:.2f} m)  {v.get('t_ms') or 0:.0f} ms")
    print(json.dumps(rnd, ensure_ascii=False, indent=0)[:2500])
    print(json.dumps(rf, ensure_ascii=False, indent=0)[:3000])
    fig(paths, f07, rnd, rf)


if __name__ == "__main__":
    main()
