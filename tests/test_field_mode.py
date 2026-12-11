"""현장 모드 (dpo.field): 소규모 금지구역 회피 경로, X650 배터리 예측, 미션·지오펜스 출력, HTTP API.
실행: PYTHONPATH=src pytest -q tests/test_field_mode.py"""
import json
import math
import threading
import urllib.error
import urllib.request

import pytest

shapely = pytest.importorskip("shapely")
from shapely.geometry import LineString, Polygon  # noqa: E402

from dpo import field as F  # noqa: E402


def _ex(**kw):
    d = json.loads(json.dumps(F.EXAMPLE))
    d.update(kw)
    return d


def _local(res, req):
    fr = F.Frame(*req["start"])
    path = [fr.xy(*p) for p in res["path"]]
    zones = [Polygon([fr.xy(*q) for q in z["polygon"]]) for z in req["no_fly"]]
    return fr, path, zones


def test_goseong_example_keeps_full_buffer():
    req = _ex()
    r = F.plan(req)
    assert r["ok"] and r["decision"]["go"]
    fr, path, zones = _local(r, req)
    need = 1.0 + F.X650_FIELD["tracking_m"] + F.X650_FIELD["radius_m"]
    for z in zones:
        assert z.distance(LineString(path)) >= need - 1e-3        # 업체 파일럿 경로는 1.00 m
    assert r["mission_path"][0] == r["mission_path"][-1]           # 왕복: 홈으로 돌아옴
    assert 250 < r["battery"]["predicted_mah"] < 400              # 11/27 같은 배치 실측 282–342 mAh
    assert r["battery"]["predicted_mah_p95"] > r["battery"]["predicted_mah"]


def test_goal_inside_buffer_is_rejected_with_suggestion():
    with pytest.raises(ValueError, match="가장 가까운 가능 지점"):
        F.plan(_ex(snap_goal=False))


def test_blocked_corridor_reports_no_path():
    # 출발점 주위를 금지구역 네 개로 막는다
    s = F.EXAMPLE["start"]
    fr = F.Frame(*s)
    walls = []
    for cx, cy, hx, hy in ((0, 8, 12, 1), (0, -8, 12, 1), (8, 0, 1, 12), (-8, 0, 1, 12)):
        walls.append(dict(polygon=[list(fr.ll(cx + a * hx, cy + b * hy)) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], margin_m=1.0))
    with pytest.raises(ValueError, match="경로가 없습니다"):
        F.plan(dict(start=s, goal=list(fr.ll(0, 30)), no_fly=walls))


def test_flyable_area_is_respected():
    s = F.EXAMPLE["start"]
    fr = F.Frame(*s)
    # 폭 12 m 복도, 가운데에 5 m 금지구역 → 옆으로 돌아야 하고 복도 밖으로 나가면 안 된다
    corridor = [list(fr.ll(x, y)) for x, y in ((-6, -5), (6, -5), (6, 60), (-6, 60))]
    zone = [list(fr.ll(x, y)) for x, y in ((-2.5, 25), (2.5, 25), (2.5, 30), (-2.5, 30))]
    req = dict(start=s, goal=list(fr.ll(0, 55)), no_fly=[dict(polygon=zone, margin_m=1.0)], flyable_area=corridor,
               max_speed_ms=5, altitude_m=10)
    r = F.plan(req)
    path = LineString([fr.xy(*p) for p in r["path"]])
    inner = Polygon([fr.xy(*q) for q in corridor]).buffer(-(F.X650_FIELD["tracking_m"] + F.X650_FIELD["radius_m"]) + 1e-6)
    assert inner.covers(path)
    assert Polygon([fr.xy(*q) for q in zone]).distance(path) >= 2.02 - 1e-3
    # 복도를 너무 좁히면 계획 불가
    narrow = [list(fr.ll(x, y)) for x, y in ((-4, -5), (4, -5), (4, 60), (-4, 60))]
    with pytest.raises(ValueError):
        F.plan(dict(req, flyable_area=narrow))


def test_waypoints_file_matches_company_layout():
    r = F.plan(_ex())
    lines = r["waypoints"].strip().splitlines()
    assert lines[0] == "QGC WPL 110"
    cmds = [int(l.split("\t")[3]) for l in lines[1:]]
    assert cmds[:3] == [16, 22, 178] and cmds[-1] == 20               # 홈 · 이륙 · 속도 · … · RTL (11/27 미션과 같은 구성)
    assert all(int(l.split("\t")[2]) == 3 for l in lines[2:])         # 상대 고도
    spd = lines[3].split("\t")
    assert float(spd[5]) == pytest.approx(3.0)
    one_way = F.plan(_ex(round_trip=False))
    assert int(one_way["waypoints"].strip().splitlines()[-1].split("\t")[3]) == 21   # 편도: 목적지에 착륙


def test_fence_plan_has_exclusion_polygons():
    r = F.plan(_ex())
    gf = r["fence_plan"]["geoFence"]["polygons"]
    assert len(gf) == 2 and all(not p["inclusion"] for p in gf)


def test_battery_decision_uses_upper_bound():
    r = F.plan(_ex(battery=dict(remaining_pct=23.0)))
    assert not r["decision"]["go"]                     # 23 % − 약 3.4 % < 20 %
    r = F.plan(_ex(battery=dict(remaining_mah=9000)))
    assert r["decision"]["go"] and r["battery"]["start_pct"] == 90.0


def test_prediction_matches_1127_flights():
    # F02 (107 m 왕복, 15 m, 3 m/s): 실측 이륙~착지 679 mAh, F08 (3 m, 3 m/s, 구간 6): 282 mAh
    p = F.predict([108.18, 108.18], 15.0, 3.0)
    assert p["mah_total"] - F.X650_FIELD["ground_mah"] == pytest.approx(679, rel=0.06)
    p = F.predict([22.21, 8.35, 4.8, 4.8, 8.35, 22.21], 3.0, 3.0)
    assert p["mah_total"] - F.X650_FIELD["ground_mah"] == pytest.approx(282, rel=0.1)


@pytest.mark.parametrize("bad", [dict(max_speed_ms=50), dict(altitude_m=500), dict(start=[200, 1]),
                                 dict(no_fly=[dict(polygon=[[35.0, 128.0], [35.0, 128.0001]])]),
                                 dict(goal=[35.1, 128.389])])
def test_input_validation(bad):
    with pytest.raises(ValueError):
        F.plan(_ex(**bad))


def test_http_api_roundtrip():
    from http.server import ThreadingHTTPServer
    srv_holder = {}

    orig = ThreadingHTTPServer.serve_forever

    def capture(self, *a, **k):
        srv_holder["s"] = self
        return orig(self, *a, **k)

    ThreadingHTTPServer.serve_forever = capture
    try:
        th = threading.Thread(target=F.serve, kwargs=dict(port=0), daemon=True)
        th.start()
        for _ in range(100):
            if "s" in srv_holder:
                break
            threading.Event().wait(0.02)
        s = srv_holder["s"]
        url = f"http://127.0.0.1:{s.server_address[1]}/api/field/plan"
        rq = urllib.request.Request(url, data=json.dumps(F.EXAMPLE).encode(), headers={"Content-Type": "application/json"})
        out = json.loads(urllib.request.urlopen(rq, timeout=10).read())
        assert out["ok"] and out["waypoints"].startswith("QGC WPL 110")
        rq = urllib.request.Request(url, data=b'{"start": [1, 2]}', headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(rq, timeout=10)
        assert ei.value.code == 400
        # 운용 화면과 정적 파일, 활주로 포함 예시
        base = f"http://127.0.0.1:{s.server_address[1]}"
        page = urllib.request.urlopen(base + "/", timeout=10)
        assert page.headers["Content-Type"].startswith("text/html") and "현장 경로 계획" in page.read().decode("utf-8")
        assert b"runPlan" in urllib.request.urlopen(base + "/static/field.js", timeout=10).read()
        assert urllib.request.urlopen(base + "/static/vendor/leaflet.js", timeout=10).status == 200
        for bad in ("/static/../field.py", "/static/..%2F..%2Ffield.py", "/static/nothing.js"):
            with pytest.raises(urllib.error.HTTPError) as ei:
                urllib.request.urlopen(base + bad, timeout=10)
            assert ei.value.code == 404
        ex = json.loads(urllib.request.urlopen(base + "/api/field/example?runway=1", timeout=10).read())
        assert ex["flyable_area"] == F.RUNWAY_ASSUMED and F.plan(ex)["ok"]
        s.shutdown()
    finally:
        ThreadingHTTPServer.serve_forever = orig


def test_random_runway_layouts_never_violate_buffer():
    import numpy as np
    rng = np.random.default_rng(7)
    s = F.EXAMPLE["start"]
    fr = F.Frame(*s)
    rw = [list(fr.ll(x, y)) for x, y in ((-10, -10), (10, -10), (10, 190), (-10, 190))]
    n_ok = 0
    for _ in range(40):
        zones = []
        for j in range(int(rng.integers(1, 5))):
            cx, cy, h, a = rng.uniform(-7, 7), rng.uniform(15, 170), rng.uniform(2, 3), rng.uniform(0, math.pi / 2)
            pts = [(cx + h * (math.cos(a) * u - math.sin(a) * v), cy + h * (math.sin(a) * u + math.cos(a) * v))
                   for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            zones.append(dict(polygon=[list(fr.ll(*p)) for p in pts], margin_m=1.0))
        req = dict(start=s, goal=list(fr.ll(rng.uniform(-6, 6), 180)), no_fly=zones, flyable_area=rw, snap_goal=True)
        try:
            r = F.plan(req)
        except ValueError:
            continue
        n_ok += 1
        for nm, d in r["clearance"]["planned_min_m"].items():
            assert d + 1e-3 >= r["clearance"]["required_m"][nm]
    assert n_ok >= 30


# ---------------------------------------------------------------- 3차원: 장애물 높이
def _req3d(ha, hb, **kw):
    req = json.loads(json.dumps(F.EXAMPLE))
    for z, h in zip(req["no_fly"], (ha, hb)):
        if h is not None:
            z["height_m"] = h
    req.update(kw)
    return req


def test_3d_low_obstacle_is_flown_over_when_cheaper():
    r = F.plan(_req3d(2.0, 5.0))
    t3 = r["three_d"]
    assert r["altitude_m"] == 4.0 and t3["altitude_m"] == 4.0          # A 꼭대기 2 m + 수직 여유 2 m
    modes = {z["name"]: z["mode"] for z in t3["zones"]}
    assert modes == {"A": "over", "B": "avoid"}
    assert r["clearance"]["vertical_m"]["A"] >= 2.0 and "A" not in r["clearance"]["planned_min_m"]
    assert r["clearance"]["planned_min_m"]["B"] >= r["clearance"]["required_m"]["B"] - 1e-3
    chosen = [a for a in t3["alternatives"] if a["chosen"]]
    assert len(chosen) == 1 and chosen[0]["mah"] == min(a["mah"] for a in t3["alternatives"] if a["ok"])
    # 위로 넘는 장애물은 FC 지오펜스(2차원 배제 다각형)에 넣지 않는다 – 넣으면 넘어갈 때 FENCE_ACTION 이 걸림
    assert len([p for p in r["fence_plan"]["geoFence"]["polygons"] if not p["inclusion"]]) == 1
    assert "RTL_ALT" in r["fc_settings"]
    # 미션의 모든 경로점·이륙 고도가 선택 고도
    alts = [float(l.split("\t")[10]) for l in r["waypoints"].splitlines()[1:] if l.split("\t")[3] in ("16", "22") and l.split("\t")[0] != "0"]
    assert alts and all(a == 4.0 for a in alts)


def test_3d_tall_obstacle_or_no_height_is_avoided():
    base = F.plan(_req3d(None, None))
    assert base["three_d"]["alternatives"] == [dict(altitude_m=3.0, over=[], avoid=["A", "B"], ok=True, time_s=base["time_s"],
                                                     mah=base["battery"]["predicted_mah"], mah_p95=base["battery"]["predicted_mah_p95"],
                                                     length_m=base["one_way_m"], n_waypoints=base["n_waypoints"], chosen=True)]
    tall = F.plan(_req3d(40.0, 40.0))                 # 최대 고도 30 m 를 넘는 장애물은 돌아감
    assert tall["altitude_m"] == 3.0 and len(tall["three_d"]["alternatives"]) == 1
    no_climb = F.plan(_req3d(1.0, 1.0, climb_over=False))
    assert no_climb["altitude_m"] == 3.0
    low = F.plan(_req3d(0.5, 0.5, altitude_m=5.0))   # 비행 고도가 이미 꼭대기 + 여유 이상이면 그 고도에서 그냥 지나감
    assert low["altitude_m"] == 5.0 and {z["mode"] for z in low["three_d"]["zones"]} == {"over"}


def test_3d_rejects_takeoff_next_to_overflown_obstacle():
    req = _req3d(2.0, None)
    a = req["no_fly"][0]["polygon"]
    # 출발점을 A 바로 옆 (꼭짓점에서 0.3 m) 으로: 2차원으로는 여유 안이라 원래도 안 되고, 3차원에서도 넘어가는 안이 '수직 이착륙' 으로 막혀야 함
    lat0, lon0 = a[0]
    req["start"] = [lat0 - 0.3 / 111320.0, lon0]
    with pytest.raises(ValueError):
        F.plan(req)


def test_3d_input_validation():
    with pytest.raises(ValueError, match="height_m"):
        F.plan(_req3d(-1.0, None))
    with pytest.raises(ValueError, match="max_altitude_m"):
        F.plan(_req3d(2.0, None, max_altitude_m=2.0))


# ---------------------------------------------------------------- 신뢰수준 · 바람 불확실성 · 현장 기상
def test_confidence_level_widens_upper_bound_and_wind_info_narrows_it():
    up = {}
    for c in (80, 90, 95, 99):
        r = F.plan(_ex(confidence_pct=c))
        b = r["battery"]
        up[c] = b["predicted_mah_p95"]
        assert b["confidence"]["level_pct"] == c and r["decision"]["confidence_pct"] == c
        assert f"신뢰수준 {c} %" in r["decision"]["reason"]
    assert up[80] < up[90] < up[95] < up[99]
    base = F.plan(_ex())                                   # 바람 모름 (±3 m/s)
    assert base["battery"]["confidence"]["wind_source"] == "unknown" and any("바람 정보 없음" in w for w in base["warnings"])
    # 11/27 실측 9회의 오차 (−6.5 ~ +7.7 %) 를 95 % 상한이 덮는다
    assert base["battery"]["confidence"]["margin_pct_of_pred"] >= 7.7
    w = dict(speed_ms=0.0, from_deg=0.0)
    fc = F.plan(_ex(wind=dict(w, source="forecast")))
    vh = F.plan(_ex(wind=dict(w, source="vehicle")))
    m = lambda r: r["battery"]["confidence"]["margin_mah"]  # noqa: E731
    assert m(vh) < m(fc) < m(base)                          # 바람을 잘 알수록 여유가 준다
    assert fc["battery"]["confidence"]["wind_uncertainty_ms"] == 1.9
    gust = F.plan(_ex(wind=dict(w, source="vehicle", gust_ms=8.0)))
    assert gust["battery"]["confidence"]["wind_uncertainty_ms"] == 4.0   # 돌풍이 크면 넓게
    with pytest.raises(ValueError, match="confidence_pct"):
        F.plan(_ex(confidence_pct=30))
    with pytest.raises(ValueError, match="source"):
        F.plan(_ex(wind=dict(w, source="guess")))


def test_confidence_decides_go_no_go_near_reserve():
    """예비 20 % 근처: 같은 임무가 신뢰수준 80 % 에서는 가능, 99 % 에서는 불가. 예비를 지킬 확률이 함께 나온다."""
    start = 2400.0
    for _ in range(4):                                # 잔량이 낮으면 전압 강하 몫이 상한에 더해지므로 그 잔량에서의 상한으로 맞춘다
        need = F.plan(_ex(battery=dict(remaining_mah=start)))["battery"]["predicted_mah_p95"]
        start = 2000.0 + need + 2.0                   # 95 % 상한으로 겨우 가능
    lo = F.plan(_ex(battery=dict(remaining_mah=start), confidence_pct=80))
    mid = F.plan(_ex(battery=dict(remaining_mah=start), confidence_pct=95))
    hi = F.plan(_ex(battery=dict(remaining_mah=start), confidence_pct=99))
    assert lo["decision"]["go"] and mid["decision"]["go"] and not hi["decision"]["go"]
    p = mid["decision"]["reserve_kept_prob_pct"]
    assert 95.0 <= p < 97.0
    assert F.plan(_ex())["decision"]["reserve_kept_prob_pct"] == 99.9
    assert abs(F._t_cdf(F._t_quantile(0.95, 8), 8) - 0.95) < 1e-6 and abs(F._t_quantile(0.95, 8) - 1.8595) < 1e-3


def test_fetch_weather_parses_and_scales_to_altitude():
    seen = {}

    def fake(url):
        seen["url"] = url
        return json.dumps(dict(timezone="Asia/Seoul", current=dict(time="2026-12-11T14:00", wind_speed_10m=4.0, wind_direction_10m=230,
                                                                    wind_gusts_10m=7.0, temperature_2m=8.0),
                               minutely_15=dict(wind_speed_10m=[4.0, 4.5, 3.5, None], wind_gusts_10m=[7.0, 8.0, 6.0, None]))).encode()
    w = F.fetch_weather(35.02061234, 128.38912345, 3.0, _open=fake)
    assert "latitude=35.02&" in seen["url"] and "longitude=128.39&" in seen["url"]        # 좌표는 약 1 km 로 줄여 보냄
    k = math.log(3.0 / 0.05) / math.log(10.0 / 0.05)
    assert w["speed_ms"] == round(4.0 * k, 1) and w["from_deg"] == 230 and w["gust_ms"] == round(7.0 * k, 1)
    assert w["source"] == "forecast" and w["uncertainty_ms"] == 1.9 and w["next_2h"]["speed_max_ms"] == round(4.5 * k, 1)
    r = F.plan(_ex(wind={k2: w[k2] for k2 in ("speed_ms", "from_deg", "gust_ms", "source", "uncertainty_ms")}))
    assert r["battery"]["confidence"]["wind_source"] == "forecast"


def test_extrapolation_flag_and_extra_margin_on_long_route():
    """11/27 범위 안의 예시는 외삽이 아니고, 긴 편도는 외삽으로 표시되며 전압 강하·기울기 불확실성이 상한에 들어간다."""
    short = F.plan(F.parse_request(F.EXAMPLE))
    assert short["extrapolation"]["within"] and short["extrapolation"]["factor"] <= 1.0
    assert short["battery"]["confidence"]["sag_mah"] == 0.0
    assert not any(w.startswith("외삽") for w in short["warnings"])
    # 긴 편도 1.5 km, 바람(예보) 있음
    lat, lon = F.EXAMPLE["start"]
    req = dict(start=[lat, lon], goal=[lat + 1500 / 111320.0, lon], max_speed_ms=5, altitude_m=10, round_trip=False,
               battery=dict(remaining_pct=60, capacity_mah=10000), wind=dict(speed_ms=4, from_deg=180, source="forecast"))
    r = F.plan(F.parse_request(req))
    ex, cf = r["extrapolation"], r["battery"]["confidence"]
    assert not ex["within"] and ex["factor"] > 5 and "구간 길이" in ex["beyond"]
    assert cf["sag_mah"] > 0 and cf["sd_coef_mah"] > 0
    assert any(w.startswith("외삽") for w in r["warnings"])
    # 같은 임무를 완충 배터리로 하면 전압 강하 몫이 줄어든다
    r2 = F.plan(F.parse_request(dict(req, battery=dict(remaining_pct=100, capacity_mah=10000))))
    assert r2["battery"]["confidence"]["sag_mah"] < cf["sag_mah"]
    assert r2["battery"]["predicted_mah"] == r["battery"]["predicted_mah"]


def test_cell_volt_inverts_ocv_table():
    assert abs(F.cell_volt(100) - 4.20) < 1e-9 and abs(F.cell_volt(50) - 3.84) < 1e-9 and abs(F.cell_volt(0) - 3.27) < 1e-9
    assert F.cell_volt(20) < F.cell_volt(60) < F.cell_volt(90)
