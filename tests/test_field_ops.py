"""현장 운용 (dpo.field_ops): 실시간 분석기, 미션·지오펜스 탑재/대조, 모의 기체 리허설, 로그 재생, HTTP.
실행: PYTHONPATH=src pytest -q tests/test_field_ops.py"""
import glob
import json
import math
import threading
import time
import urllib.error
import urllib.request

import pytest

pytest.importorskip("shapely")
pytest.importorskip("pymavlink")

from dpo import field as F  # noqa: E402
from dpo import field_ops as O  # noqa: E402

F09 = glob.glob(r"D:/drone flight algorithm/20261127_고성비행시험_자료/자동비행/*F09*/*.BIN")


def _plan():
    req = json.loads(json.dumps(F.EXAMPLE))
    return req, O.FlightPlan.from_plan(F.plan(req), req)


def _fly(plan, offset=(0.0, 0.0), drain=1.0, dt=0.2):
    """계획 경로를 따라가는 표본 (offset 만큼 옆으로 밀림)."""
    fr, out, t, mah = plan.frame, [], 0.0, 1000.0
    out.append(dict(t=t, lat=plan.path_ll[0][0], lon=plan.path_ll[0][1], alt=0.0, armed=True, mode="AUTO", fix=6, mah=mah))
    for _ in range(int(plan.pred["takeoff_s"] / dt)):
        t += dt; mah += F.X650_FIELD["rate_takeoff"] * dt * drain
        out.append(dict(out[-1], t=t, alt=min(plan.alt, out[-1]["alt"] + 2.5 * dt), mah=mah))
    for (ax, ay), (bx, by), ts in zip(plan.path[:-1], plan.path[1:], plan.pred["leg_s"]):
        n = max(1, int(ts / dt))
        for k in range(1, n + 1):
            f = k / n
            t += dt; mah += F.X650_FIELD["rate_cruise"] * dt * drain
            lat, lon = fr.ll(ax + f * (bx - ax) + offset[0], ay + f * (by - ay) + offset[1])
            out.append(dict(out[-1], t=t, lat=lat, lon=lon, alt=plan.alt, mah=mah))
    for _ in range(int(plan.pred["landing_s"] / dt)):
        t += dt; mah += F.X650_FIELD["rate_descent"] * dt * drain
        out.append(dict(out[-1], t=t, alt=max(0.0, out[-1]["alt"] - 1.0 * dt), mah=mah))
    out.append(dict(out[-1], t=t + dt, armed=False))
    return out


def test_monitor_nominal_flight_has_no_alarm(tmp_path):
    _, plan = _plan()
    m = O.Monitor(plan, record_dir=tmp_path)
    for s in _fly(plan):
        st = m.update(s)
    r = st["report"]
    assert r and r["alarms"] == 0
    assert 0.9 < r["model_ratio"] < 1.1
    assert all(v >= 1.0 for v in r["min_clearance_tip"].values())
    assert r["max_xtrack"] < 0.2
    for f in ("telemetry.csv", "events.jsonl", "report.json"):
        assert (tmp_path / f).is_file()
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["alarms"] == 0


def test_monitor_flags_drift_into_buffer_and_overdrain():
    _, plan = _plan()
    m = O.Monitor(plan)
    for s in _fly(plan, offset=(1.4, 0.0), drain=1.25):     # 동쪽으로 1.4 m 밀림 → 구역 여유 침범, 소모 +25 %
        m.update(s)
    r = m.report
    codes = {e["code"] for e in r["events"] if e["level"] in ("alarm", "warn")}
    assert "xtrack" in codes and "mah" in codes
    assert any(c.startswith("clear_") for c in codes)
    assert r["alarms"] > 0 and any("침범" in row[3] or "초과" in row[3] for row in r["rows"])
    assert r["model_ratio"] > 1.15


def test_compare_mission_detects_changes():
    _, plan = _plan()
    got = json.loads(json.dumps(plan.items))
    assert O.compare_mission(plan.items, got)[0]
    got[3]["lat"] += 2e-6                                      # 약 0.2 m
    got[2]["p"][1] = 5.0
    ok, diffs = O.compare_mission(plan.items, got)
    assert not ok and any("위치" in d for d in diffs) and any("속도" in d for d in diffs)
    assert not O.compare_mission(plan.items, got[:-1])[0]
    assert not O.compare_mission(plan.items, None)[0]


def test_fence_items_vertex_count():
    fi = O.fence_items([(False, [(1, 2), (1, 3), (2, 3), (2, 2)]), (True, [(0, 0), (0, 5), (5, 5)])])
    assert [f["cmd"] for f in fi] == [O.FENCE_EXCL] * 4 + [O.FENCE_INCL] * 3
    assert [f["p"][0] for f in fi] == [4] * 4 + [3] * 3


# 11/27 시동 직전 (전압 V, 기체 표시 %) – 로그 11개 (BATT_MONITOR=21, 두 배터리 모두 가득 찬 채 FC 를 켬)
START_1127 = [(23.69, 72), (23.78, 76), (25.00, 99), (24.67, 93), (24.37, 86), (23.88, 79), (24.87, 97), (24.57, 91), (24.44, 87),
              (24.19, 84), (23.95, 81)]


def test_battery_state_agrees_with_1127_starts():
    """정상 충전 배터리에서는 기체 표시를 그대로 쓰고 경고하지 않는다 (전압 추정은 2–5 %p 낮게, 안전한 쪽)."""
    for v, fc in START_1127:
        b = O.battery_state(dict(volt=v, remaining_pct=fc, curr=0.5, armed=False), 10000)
        assert b["level"] == "ok" and b["pct"] == fc, (v, fc, b)
        assert -5.0 <= b["ocv_pct"] - fc <= 0.0


def test_battery_state_catches_partial_pack():
    """덜 충전된 배터리: FC 는 전원 켤 때 가득 찼다고 봐서 100 % → 전압 기준의 낮은 값으로 계획하고 경고."""
    b = O.battery_state(dict(volt=6 * 3.87, remaining_pct=100.0, curr=0.5, armed=False), 10000)
    assert b["level"] == "warn" and 58 <= b["pct"] <= 62 and b["mah"] == round(b["pct"] * 100)
    # 시동 중·큰 전류에서는 전압으로 추정하지 않는다
    b2 = O.battery_state(dict(volt=6 * 3.6, remaining_pct=80.0, curr=20.0, armed=True), 10000)
    assert b2["ocv_pct"] is None and b2["pct"] == 80.0
    # 셀 수가 맞지 않으면 전압 추정을 하지 않는다 (예: 4S 를 6S 로 봄)
    assert O.battery_state(dict(volt=16.4, remaining_pct=90.0, curr=0.3), 10000)["ocv_pct"] is None


def test_battery_verdict_uses_vehicle_value_not_input():
    req, plan = _plan()
    low = O.battery_state(dict(volt=6 * 3.74, remaining_pct=100.0, curr=0.4), plan.capacity)     # 실제 약 22 %
    item, lvl, msg = O.battery_verdict(low, plan)
    assert lvl == "fail" and "불가" in msg and "다시 계획" in msg


def test_sim_partial_pack_replan(tmp_path):
    """모의 기체 '덜 충전 배터리': 점검이 기체 값을 찾아내고, 그 값으로 다시 계획하면 분석 기준도 바뀐다."""
    req, _ = _plan()
    req["battery"] = dict(capacity_mah=10000, remaining_pct=100)
    S = O.Session(out_root=tmp_path)
    S.set_plan(req)
    S.connect("sim", speed=10.0, faults=dict(fc_full=True, start_pct=60))
    try:
        time.sleep(1.5)
        S.check()
        b = S.battery
        assert b["fc_pct"] == 100 and 57 <= b["pct"] <= 61
        bat = next(c for c in S.checks if c["item"] == "배터리")
        assert bat["level"] == "warn" and "다시 계획" in bat["msg"]
        req["battery"]["remaining_pct"] = int(b["pct"])
        S.set_plan(req)
        assert S.mon.start_mah == S.plan.start_mah == int(b["pct"]) * 100
        S.check()
        assert "다시 계획" not in next(c for c in S.checks if c["item"] == "배터리")["msg"]
    finally:
        S.disconnect()


def test_connect_without_plan_gives_vehicle_data_and_tlog(tmp_path):
    """계획 없이 연결해도 기체 데이터(위치·GPS·배터리·EKF·무선·매개변수)를 받고, 받은 MAVLink 를 .tlog 로 남긴다."""
    S = O.Session(out_root=tmp_path)
    S.connect("sim", speed=1.0)
    try:
        time.sleep(3.0)
        v = S.state()["vehicle"]
        assert v["sysid"] == 1 and v["lat"] is not None and v["fix_name"] == "RTK Fixed"
        assert v["ekf_ok"] is True and v["prearm_ok"] is True and v["radio"]["rssi"] > 0
        assert v["params"].get("BATT_CAPACITY") == 10000 and v["battery"]["pct"] is not None
        with pytest.raises(ValueError, match="경로 계획"):
            S.check()
        req, _ = _plan()
        S.set_plan(req)                       # 연결된 채 계획 → 분석 기준이 생기고 점검 가능
        assert S.mon is not None and any(c["item"] == "배터리" for c in S.check())
    finally:
        S.disconnect()
    tl = S.dir / "telemetry.tlog"
    assert tl.exists() and tl.stat().st_size > 1000
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(str(tl))
    types = set()
    while True:
        g = m.recv_match()
        if g is None:
            break
        types.add(g.get_type())
    m.close()
    assert {"HEARTBEAT", "GLOBAL_POSITION_INT", "BATTERY_STATUS"} <= types


def test_connect_reports_unreachable_serial(tmp_path):
    S = O.Session(out_root=tmp_path)
    with pytest.raises(ValueError):
        S.connect("link", url="COM250", baud="auto")


def test_rehearsal_with_sim_vehicle(tmp_path):
    """모의 기체(MAVLink TCP): 점검 → 미션·지오펜스 올리기 + 대조 → 이륙 → 실시간 분석 → 보고서."""
    req = json.loads(json.dumps(F.EXAMPLE))
    S = O.Session(out_root=tmp_path)
    S.set_plan(req)
    try:
        S.connect("sim", speed=10.0)
        time.sleep(0.8)
        checks = {c["item"]: c["level"] for c in S.check()}
        assert checks["GPS"] == "ok" and checks["출발점"] == "ok"
        assert checks["FENCE_ENABLE"] == "warn"                 # 11/27 처럼 꺼져 있음을 알려야 함
        up = S.upload(fence=True)
        assert [u["level"] for u in up[:4]] == ["ok"] * 4, up
        S.sim_start()
        time.sleep(0.5)                                         # 시동 상태가 텔레메트리로 올 때까지
        with pytest.raises(ValueError):
            S.upload()                                         # 시동 중에는 올리지 않음
        t0 = time.time()
        while time.time() - t0 < 30 and not (S.mon and S.mon.report):
            time.sleep(0.2)
        r = S.mon.report
        assert r is not None, S.state()
        assert r["alarms"] == 0
        assert 0.8 < r["model_ratio"] < 1.15
        assert (S.dir / "report.json").is_file() and (S.dir / "mission.waypoints").is_file()
    finally:
        S.disconnect()


@pytest.mark.skipif(not F09, reason="11/27 비행 로그 없음")
def test_replay_f09_catches_zone_a_breach(tmp_path):
    samples, cmds = O.read_bin(F09[0])
    plan = O.FlightPlan.from_mission(cmds, F.EXAMPLE)
    assert plan.end == "rtl" and abs(plan.speed - 3.0) < 1e-6 and len(plan.legs) == 6
    m = O.Monitor(plan, record_dir=tmp_path)
    for s in samples:
        m.update(s)
    r = m.finish()
    a = r["min_clearance_tip"]["A"]
    assert abs(a + plan.radius - 0.77) < 0.03                  # 로그 분석: 기체 중심 최소 0.77 m
    assert r["alarms"] >= 1
    assert abs(r["mah_used"] / r["mah_pred"] - 1) < 0.08        # 소모 예측 −2.5 %


def test_http_ops_endpoints(tmp_path):
    from http.server import ThreadingHTTPServer  # noqa: F401
    import socket
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
    th = threading.Thread(target=F.serve, kwargs=dict(host="127.0.0.1", port=port, flights_dir=str(tmp_path)), daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/api/field/health", timeout=1); break
        except Exception:  # noqa
            time.sleep(0.1)

    def post(act, body):
        rq = urllib.request.Request(base + "/api/field/ops/" + act, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            return 200, json.loads(urllib.request.urlopen(rq, timeout=10).read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    st = json.loads(urllib.request.urlopen(base + "/api/field/ops/state", timeout=5).read())
    assert st["connected"] is False
    assert post("check", {})[0] == 400                          # 연결 전 점검은 거부
    code, js = post("plan", json.loads(json.dumps(F.EXAMPLE)))
    assert code == 200 and js["n_items"] == 8
    assert post("nope", {})[0] == 404
    assert urllib.request.urlopen(base + "/static/field_ops.js", timeout=5).status == 200
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(base + "/api/field/ops/file/..%2F..%2Fsecret", timeout=5)
    ports = json.loads(urllib.request.urlopen(base + "/api/field/ops/ports", timeout=5).read())
    assert ports["ok"] is True


def test_3d_plan_monitor_uses_chosen_altitude_and_overflown_zone():
    """3차원 계획 (A 꼭대기 2 m → 4 m 로 위로 넘음): 미션 고도·감시 기준이 4 m, A 는 수평 이격 대신 높이 여유로 감시."""
    req = json.loads(json.dumps(F.EXAMPLE))
    req["no_fly"][0]["height_m"] = 2.0
    req["no_fly"][1]["height_m"] = 5.0
    res = F.plan(req)
    assert res["altitude_m"] == 4.0
    fp = O.FlightPlan.from_plan(res, req)
    assert fp.alt == 4.0 and [z.name for z in fp.zones] == ["B"] and [z.name for z, _ in fp.over] == ["A"]
    assert all(it["alt"] == 4.0 for it in fp.items[1:] if it["cmd"] in (16, 22))
    m = O.Monitor(fp)
    # A 가운데 위를 낮게 (2.5 m) 지나가면 높이 여유 경보
    ax, ay = map(lambda v: sum(v) / len(v), zip(*[fp.frame.xy(*p) for p in req["no_fly"][0]["polygon"]]))
    lat, lon = fp.frame.ll(ax, ay)
    st = None
    for i, a in enumerate((0.0, 2.0, 4.0, 2.5)):
        st = m.update(dict(t=float(i), lat=lat if i == 3 else fp.path_ll[0][0], lon=lon if i == 3 else fp.path_ll[0][1],
                           alt=a, mah=10.0 * i, armed=True, mode="AUTO", fix=6))
    assert any(c.startswith("vclear_A") for c in m.active) and m.active["vclear_A"][0] == "alarm"
    assert st["vclear"]["A"]["vertical"] == 0.5 and "A" not in st["clearance"]
