"""육각형 격자 (hexagon grid): 구역 표현과 경로 탐색.

물류 배차 시스템에서 쓰는 '육각형 셀 → 다각형화 → 내부 구멍 제거' 방식(권역 설정)을 비행 구역에 적용한다.
  cells_of(geom, rule)     다각형을 덮는 셀 집합 (중심 포함 / 겹침 / 완전 포함)
  cells_to_polygon(cells)  셀 합집합 → 다각형 (fill_holes=True 면 내부 구멍 제거: 그림의 마지막 단계)
  astar(...)               6방향 이웃 A* (이웃까지 거리가 모두 같다: 정사각 격자의 대각 왜곡이 없다)
  smooth(path, seg_ok)     연속 좌표에서 보이는 가장 먼 점으로 건너뛰기 (경로점 수 줄이기)

좌표: 평면 xy [m] (현장 모드의 Frame). 셀: 평평한 윗변(flat-top) 축 좌표 (q, r), size = 중심~꼭짓점 거리.
"""
from __future__ import annotations

import heapq
import math

SQ3 = math.sqrt(3.0)
NEIGH = ((1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1))


class HexGrid:
    def __init__(self, size: float, origin=(0.0, 0.0)):
        if size <= 0:
            raise ValueError("셀 크기는 0 보다 커야 합니다")
        self.s = float(size)
        self.o = (float(origin[0]), float(origin[1]))

    # 셀 ↔ 좌표
    def center(self, c):
        q, r = c
        return (self.o[0] + self.s * 1.5 * q, self.o[1] + self.s * SQ3 * (r + q / 2.0))

    def cell(self, p):
        x, y = p[0] - self.o[0], p[1] - self.o[1]
        q = (2.0 / 3.0 * x) / self.s
        r = (-1.0 / 3.0 * x + SQ3 / 3.0 * y) / self.s
        return _round(q, r)

    def corners(self, c):
        cx, cy = self.center(c)
        return [(cx + self.s * math.cos(math.radians(60 * k)), cy + self.s * math.sin(math.radians(60 * k))) for k in range(6)]

    def polygon(self, c):
        from shapely.geometry import Polygon
        return Polygon(self.corners(c))

    @property
    def spacing(self):
        """이웃 셀 중심 사이 거리."""
        return self.s * SQ3

    # 구역 ↔ 셀
    def cells_in_bounds(self, bounds, pad=1):
        x0, y0, x1, y1 = bounds
        q0 = int(math.floor((x0 - self.o[0]) / (1.5 * self.s))) - pad
        q1 = int(math.ceil((x1 - self.o[0]) / (1.5 * self.s))) + pad
        out = []
        for q in range(q0, q1 + 1):
            ra = int(math.floor((y0 - self.o[1]) / (SQ3 * self.s) - q / 2.0)) - pad
            rb = int(math.ceil((y1 - self.o[1]) / (SQ3 * self.s) - q / 2.0)) + pad
            out += [(q, r) for r in range(ra, rb + 1)]
        return out

    def cells_of(self, geom, rule="center"):
        """rule: 'center' 중심이 안에 / 'any' 셀이 조금이라도 겹침 (보수적 금지) / 'all' 셀 전체가 안에 (보수적 허용)."""
        from shapely import prepare
        from shapely.geometry import Point
        prepare(geom)
        out = set()
        for c in self.cells_in_bounds(geom.bounds):
            if rule == "center":
                ok = geom.covers(Point(self.center(c)))
            elif rule == "any":
                ok = geom.intersects(self.polygon(c))
            elif rule == "all":
                ok = geom.covers(self.polygon(c))
            else:
                raise ValueError(rule)
            if ok:
                out.add(c)
        return out

    def cells_to_polygon(self, cells, fill_holes=True):
        """셀 합집합을 다각형으로 (그림: 내부 육각형 제거 → 다각형화 → 내부 구멍 제거)."""
        from shapely.geometry import MultiPolygon, Polygon
        from shapely.ops import unary_union
        if not cells:
            return Polygon()
        U = unary_union([self.polygon(c).buffer(1e-9 * self.s) for c in cells]).buffer(0)
        if fill_holes:
            parts = [U] if U.geom_type == "Polygon" else list(U.geoms)
            U = MultiPolygon([Polygon(p.exterior) for p in parts]) if len(parts) > 1 else Polygon(parts[0].exterior)
        return U.simplify(1e-6 * self.s)

    def boundary_cells(self, cells):
        """외곽 셀 (이웃 중 하나라도 집합 밖): 그림 첫 단계의 '내부 육각형 제거' 결과."""
        cs = set(cells)
        return {c for c in cs if any((c[0] + dq, c[1] + dr) not in cs for dq, dr in NEIGH)}


def _round(qf, rf):
    sf = -qf - rf
    q, r, s = round(qf), round(rf), round(sf)
    dq, dr, ds = abs(q - qf), abs(r - rf), abs(s - sf)
    if dq > dr and dq > ds:
        q = -r - s
    elif dr > ds:
        r = -q - s
    return (int(q), int(r))


def hex_distance(a, b):
    dq, dr = a[0] - b[0], a[1] - b[1]
    return (abs(dq) + abs(dr) + abs(dq + dr)) // 2


def astar(grid: HexGrid, free, start, goal, cost=None, max_nodes=2_000_000):
    """free: 지나갈 수 있는 셀 집합 (또는 c → bool). cost(a_xy, b_xy): 이웃 간 비용 (기본: 거리).
    반환: 셀 목록 (start … goal) 또는 None."""
    ok = free.__contains__ if isinstance(free, (set, frozenset)) else free
    if not (ok(start) and ok(goal)):
        return None
    cost = cost or (lambda a, b: math.dist(a, b))
    h = lambda c: hex_distance(c, goal) * grid.spacing  # noqa: E731  (허용 가능한 휴리스틱: 거리 비용일 때)
    g = {start: 0.0}
    prev = {}
    pq = [(h(start), 0.0, start)]
    seen = 0
    while pq:
        f, gc, c = heapq.heappop(pq)
        if c == goal:
            out = [c]
            while c in prev:
                c = prev[c]
                out.append(c)
            return out[::-1]
        if gc > g.get(c, math.inf):
            continue
        seen += 1
        if seen > max_nodes:
            return None
        pc = grid.center(c)
        for dq, dr in NEIGH:
            n = (c[0] + dq, c[1] + dr)
            if not ok(n):
                continue
            ng = gc + cost(pc, grid.center(n))
            if ng < g.get(n, math.inf):
                g[n] = ng
                prev[n] = c
                heapq.heappush(pq, (ng + h(n), ng, n))
    return None


def smooth(pts, seg_ok):
    """보이는 가장 먼 점으로 건너뛴다 (연속 좌표의 seg_ok 로 검사하므로 안전 여유는 그대로 지켜진다)."""
    if len(pts) <= 2:
        return list(pts)
    out = [pts[0]]
    i = 0
    while i < len(pts) - 1:
        j = len(pts) - 1
        while j > i + 1 and not seg_ok(out[-1], pts[j]):
            j -= 1
        out.append(pts[j])
        i = j
    return out


def plan_path(size, S, G, keepout, fly, seg_ok, bounds, max_cells=40_000):
    """현장 모드용: 금지 여유(keepout)와 겹치지 않고 비행 가능 구역(fly) 안에 다 들어가는 셀로 A* → 펴기.
    반환: 경로 [(x, y), …] 또는 None (셀이 너무 많거나 경로 없음)."""
    from shapely import prepare
    grid = HexGrid(size, origin=S)
    x0, y0, x1, y1 = bounds
    if (x1 - x0) * (y1 - y0) / (1.5 * SQ3 * size * size) > max_cells:
        return None
    if keepout is not None:
        prepare(keepout)
    if fly is not None:
        prepare(fly)
    free = set()
    for c in grid.cells_in_bounds(bounds):
        hp = grid.polygon(c)
        if keepout is not None and keepout.intersects(hp):
            continue
        if fly is not None and not fly.covers(hp):
            continue
        free.add(c)

    def attach(p):
        best, bd = None, math.inf
        q0, r0 = grid.cell(p)
        for dq in range(-3, 4):
            for dr in range(-3, 4):
                c = (q0 + dq, r0 + dr)
                if c in free:
                    d = math.dist(grid.center(c), p)
                    if d < bd and seg_ok(p, grid.center(c)):
                        best, bd = c, d
        return best
    cs, cg = attach(S), attach(G)
    if cs is None or cg is None:
        return None
    cells = astar(grid, free, cs, cg)
    if cells is None:
        return None
    pts = [S] + [grid.center(c) for c in cells] + [G]
    path = smooth(pts, seg_ok)
    return path if all(seg_ok(a, b) for a, b in zip(path[:-1], path[1:])) else None
