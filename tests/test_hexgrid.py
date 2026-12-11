"""육각형 격자 (dpo.hexgrid) 와 현장 모드의 육각형 후보·바람 입력.
실행: PYTHONPATH=src pytest -q tests/test_hexgrid.py"""
import json
import math

import pytest

shapely = pytest.importorskip("shapely")
from shapely.geometry import LineString, Point, Polygon  # noqa: E402

from dpo import field as F  # noqa: E402
from dpo.hexgrid import HexGrid, astar, hex_distance, smooth  # noqa: E402


def test_cell_roundtrip_and_spacing():
    g = HexGrid(1.3, origin=(5.0, -2.0))
    for c in [(0, 0), (3, -1), (-4, 7), (10, 10)]:
        assert g.cell(g.center(c)) == c
    a, b = g.center((0, 0)), g.center((1, 0))
    assert math.dist(a, b) == pytest.approx(g.spacing)
    assert hex_distance((0, 0), (3, -1)) == 3


def test_cells_to_polygon_fills_holes_like_the_figure():
    # 고리 모양 셀 집합 → 구멍 있는 다각형 → 구멍 제거
    g = HexGrid(1.0)
    ring = {c for c in g.cells_in_bounds((-6, -6, 6, 6)) if 2.5 < math.dist(g.center(c), (0, 0)) < 5.0}
    with_hole = g.cells_to_polygon(ring, fill_holes=False)
    filled = g.cells_to_polygon(ring, fill_holes=True)
    assert len(with_hole.interiors) >= 1
    assert filled.geom_type == "Polygon" and len(filled.interiors) == 0
    assert filled.area > with_hole.area
    assert filled.covers(Point(0, 0))
    disc = {c for c in g.cells_in_bounds((-6, -6, 6, 6)) if math.dist(g.center(c), (0, 0)) < 5.0}
    edge = g.boundary_cells(disc)                 # 그림 첫 단계: 내부 육각형 제거
    assert edge < disc and (0, 0) not in edge


def test_any_rule_is_conservative():
    g = HexGrid(0.7)
    P = Polygon([(0, 0), (4, 0.5), (3.5, 4), (-0.5, 3)]).buffer(1.0)
    cov = g.cells_to_polygon(g.cells_of(P, "any"))
    assert cov.buffer(1e-6).covers(P)


def test_astar_and_smooth_avoid_wall():
    g = HexGrid(0.5)
    wall = Polygon([(-1, 4), (1, 4), (1, 6), (-1, 6)]).buffer(1.0)
    free = {c for c in g.cells_in_bounds((-10, -2, 10, 12)) if not wall.intersects(g.polygon(c))}
    s, t = g.cell((0, 0)), g.cell((0, 10))
    cells = astar(g, free, s, t)
    assert cells is not None and cells[0] == s and cells[-1] == t
    pts = [g.center(c) for c in cells]
    seg_ok = lambda a, b: not wall.intersects(LineString([a, b]))  # noqa: E731
    sm = smooth(pts, seg_ok)
    assert len(sm) < len(pts) and all(seg_ok(a, b) for a, b in zip(sm[:-1], sm[1:]))


def test_hybrid_never_slower_and_keeps_buffer():
    base = F.plan(dict(F.EXAMPLE, hex_hybrid=False))
    hyb = F.plan(F.EXAMPLE)
    assert hyb["time_s"] <= base["time_s"] + 1e-6
    for nm, d in hyb["clearance"]["planned_min_m"].items():
        assert d + 1e-3 >= hyb["clearance"]["required_m"][nm]
    assert hyb["planner"] in ("visibility", "hex0.5", "hex1", "hex2")


def test_wind_zero_is_identical_and_downwind_costs_more():
    a = F.predict([50.0, 50.0], 10.0, 3.0)
    b = F.predict([50.0, 50.0], 10.0, 3.0, headings=[0.0, 180.0], wind=(0.0, 0.0))
    assert a["mah_total"] == pytest.approx(b["mah_total"])
    w = (3.0, 0.0)                                         # 북쪽으로 부는 바람
    p = F.predict([50.0], 10.0, 3.0, headings=[0.0], wind=w)     # 뒷바람 → 대기속도 0 → 전력 많음
    q = F.predict([50.0], 10.0, 3.0, headings=[180.0], wind=w)   # 맞바람 → 대기속도 6
    assert p["mah"]["cruise"] > q["mah"]["cruise"]


def test_wind_input_validation_and_warning():
    with pytest.raises(ValueError):
        F.plan(dict(F.EXAMPLE, wind=dict(speed_ms=50, from_deg=0)))
    r = F.plan(dict(F.EXAMPLE, wind=dict(speed_ms=9, from_deg=230, gust_ms=12)))
    assert r["wind"]["speed_ms"] == 9 and any("바람" in w for w in r["warnings"])
    json.dumps(r)
