"""시운전 자가점검: 이 PC 에서 현장 경로 계획 프로그램이 제대로 도는지 5단계로 확인하고 결과 파일을 남긴다.

배포 패키지의 '2_자가점검.bat' 이 실행한다 (python -X utf8 app/trial_selfcheck.py <패키지 폴더>).
기체에 연결하지 않는다 (모의 기체만 씀).
"""
from __future__ import annotations

import json
import platform
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
OUT = ROOT / "자가점검_결과"
LINES: list[str] = []
RESULTS: list[tuple[str, bool, str]] = []


def say(s=""):
    print(s)
    LINES.append(s)


def step(name):
    def deco(fn):
        def run():
            say(f"\n[{len(RESULTS) + 1}] {name}")
            t0 = time.time()
            try:
                msg = fn() or ""
                ok = True
            except Exception as ex:  # noqa: BLE001
                ok, msg = False, f"{type(ex).__name__}: {ex}"
                LINES.append(traceback.format_exc())
            say(f"    → {'정상' if ok else '실패'} ({time.time() - t0:.1f} s) {msg}")
            RESULTS.append((name, ok, msg))
        return run
    return deco


@step("실행 환경")
def s_env():
    import numpy, shapely, pymavlink, serial  # noqa: E401,F401
    from dpo import __version__
    say(f"    Windows {platform.version()}, Python {platform.python_version()}, 프로그램 {__version__}")
    say(f"    numpy {numpy.__version__}, shapely {shapely.__version__}, pymavlink {pymavlink.__version__ if hasattr(pymavlink, '__version__') else ''}, pyserial {serial.__version__}")
    return "필요한 구성 요소가 모두 있음"


@step("경로 계획 (예시: 11/27 고성 배치)")
def s_plan():
    from dpo import field as F
    req = json.loads((ROOT / "예제" / "요청_예시_고성1127.json").read_text(encoding="utf-8"))
    t0 = time.time()
    res = F.plan(req)
    dt = time.time() - t0
    files = F.write_outputs(res, OUT / "계획_예시", "field")
    d = res["decision"]
    say(f"    판정 {'비행 가능' if d['go'] else '비행 불가'}, 경로점 {len(res['table'])}개, 계산 {dt:.2f} s")
    say(f"    파일: {', '.join(Path(v).name for v in files.values())}")
    if not d["go"]:
        raise RuntimeError("예시 계획이 '비행 불가' 로 나옴")
    return "QGC .waypoints · 지오펜스 .plan · 결과 JSON 생성"


@step("3차원 계획 (예시 장애물 A 2 m · B 5 m 높이)")
def s_plan3d():
    from dpo import field as F
    req = json.loads((ROOT / "예제" / "요청_예시_고성1127.json").read_text(encoding="utf-8"))
    req["no_fly"][0]["height_m"], req["no_fly"][1]["height_m"] = 2.0, 5.0
    res = F.plan(req)
    t3 = res["three_d"]
    for a in t3["alternatives"]:
        say(f"    고도 {a['altitude_m']:g} m: 위로 {','.join(a['over']) or '–'} / 돌아감 {','.join(a['avoid']) or '–'} → " +
            (f"{a['mah']:.0f} mAh, {a['time_s']:.0f} s{'  ← 선택' if a['chosen'] else ''}" if a["ok"] else "불가"))
    static = ROOT / "app" / "dpo" / "webapp" / "static"
    miss = [f for f in ("field3d.js", "vendor/three.module.min.js", "vendor/OrbitControls.js") if not (static / f).is_file()]
    if miss:
        raise RuntimeError("3D 화면 파일 없음: " + ", ".join(miss))
    if len(t3["alternatives"]) < 2 or not res["decision"]["go"]:
        raise RuntimeError("높이가 있는 장애물을 위로 넘는 안을 계산하지 못함")
    return f"고도 {t3['altitude_m']:g} m 선택, 3D 화면 파일 있음"


@step("모의 기체 리허설 (MAVLink: 점검 → 미션·지오펜스 올리기·대조 → 비행 → 보고서, 10배속)")
def s_sim():
    from dpo import field as F
    from dpo import field_ops as O
    req = json.loads((ROOT / "예제" / "요청_예시_고성1127.json").read_text(encoding="utf-8"))
    S = O.Session(out_root=OUT / "비행기록")
    S.set_plan(req)
    try:
        S.connect("sim", speed=10.0)
        time.sleep(1.0)
        bad = [c for c in S.check() if c["level"] == "fail"]
        if bad:
            raise RuntimeError("점검 불가 항목: " + ", ".join(c["item"] for c in bad))
        up = S.upload(fence=True)
        for c in up:
            say(f"    [{c['level']}] {c['item']}: {c['msg']}")
        if any(c["level"] == "fail" for c in up):
            raise RuntimeError("미션 올리기·대조 실패")
        S.sim_start()
        t0 = time.time()
        while time.time() - t0 < 60 and not (S.mon and S.mon.report):
            time.sleep(0.3)
        r = S.mon.report if S.mon else None
        if not r:
            raise RuntimeError("60 s 안에 비행이 끝나지 않음")
        say(f"    경보 {r['alarms']}건, 실측/예측 소모 {r['model_ratio']:.2f}, 기록 {S.dir.name}")
        return "리허설 완료"
    finally:
        S.disconnect()
        _ = F


@step("비행 로그 재생 (11/27 F09)")
def s_replay():
    from dpo import field as F
    from dpo import field_ops as O
    logs = sorted((ROOT / "예제").glob("*.BIN"))
    if not logs:
        return "예제 로그 없음 – 건너뜀"
    samples, cmds = O.read_bin(str(logs[0]))
    plan = O.FlightPlan.from_mission(cmds, F.EXAMPLE, name=logs[0].name)
    m = O.Monitor(plan, record_dir=OUT / "비행기록" / "replay_F09")
    for smp in samples:
        m.update(smp)
    r = m.finish()
    a = r["min_clearance_tip"].get("A")
    say(f"    금지구역 A 최소 이격: 기체 중심 {a + plan.radius:.2f} m (기체 끝 {a:.2f} m), 경보 {r['alarms']}건")
    if a is None or abs(a + plan.radius - 0.77) > 0.05:
        raise RuntimeError("로그 분석 결과(0.77 m)와 다름")
    return "로그 분석 결과와 일치 (0.77 m)"


@step("텔레메트리 포트 (COM)")
def s_ports():
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    for p in ports:
        say(f"    {p.device}: {p.description}")
    return f"{len(ports)}개 발견" + ("" if ports else " (무선 모뎀을 꽂으면 여기에 보여야 함)")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    say(f"현장 경로 계획 프로그램 시운전 자가점검  {time.strftime('%Y-%m-%d %H:%M:%S')}")
    say(f"패키지: {ROOT}")
    for fn in (s_env, s_plan, s_plan3d, s_sim, s_replay, s_ports):
        fn()
    n_ok = sum(ok for _, ok, _ in RESULTS)
    say(f"\n결과: {n_ok}/{len(RESULTS)} 정상")
    if n_ok < len(RESULTS):
        say("실패 항목이 있습니다. '자가점검_결과' 폴더를 압축해 보내 주세요.")
    else:
        say("모두 정상입니다. 이제 '1_현장경로계획_실행.bat' 으로 화면을 여십시오.")
    (OUT / "자가점검_결과.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
    say(f"결과 파일: {OUT / '자가점검_결과.txt'}")
    return 0 if n_ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
