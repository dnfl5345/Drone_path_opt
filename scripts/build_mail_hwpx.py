"""업체에 보낼 메일 본문 (HWPX, 1쪽): 12/11 시연 뒤 전달 자료와 바람 질문에 대한 답.

    python scripts/build_mail_hwpx.py [--out ../업체메일_20261211.hwpx]

[ ] 는 보내기 전에 채울 칸. 수치는 results/wind_vs_length_x650.json 에서 읽는다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_final_report_hwpx import ROOT, Writer  # noqa: E402


def build(out: Path) -> None:
    wl = json.loads((ROOT / "results" / "wind_vs_length_x650.json").read_text(encoding="utf-8"))
    a3, a5 = wl["A"]["3"]["L_1pp"], wl["A"]["5"]["L_1pp"]
    sl = json.loads((ROOT / "results" / "extrapolation_x650.json").read_text(encoding="utf-8"))["slope"]["legs_program"]
    l5 = [a5 * sl["b"] / sl["b_ci95"][0], a5 * sl["b"] / sl["b_ci95"][1]]
    w = Writer()
    doc = w.doc
    w.center("메일 본문 (업체 전달용)", 13, bold=True)
    doc.paragraphs[0].add_page_hiding(header=True, footer=True, page_num=True)
    w.p("제목: [KETI] 배터리 잔존 용량 기반 현장 경로 계획 프로그램(3차원) 전달 및 바람 관련 질문 회신")
    w.p("[담당자명]님, 안녕하세요. 한국전자기술연구원 [이름]입니다.")
    w.p("오늘 시연에 시간 내 주셔서 감사합니다. 시연한 프로그램과 자료를 보내 드리고, 질문하신 바람 정보의 의미를 정리했습니다.")
    w.h2("1. 보내 드리는 자료")
    w.b("현장경로계획_시운전_20261207.zip (36 MB): 압축을 풀어 2_자가점검.bat('6/6 정상' 확인) → 1_현장경로계획_실행.bat. 설치·인터넷 없이 동작합니다.")
    w.b("현장경로계획_따라하기_20261211.hwpx: 버튼을 누르는 순서대로 화면을 찍은 실무자용 가이드입니다. X650 에 경로를 넣는 버튼은 ⑤ 비행 탭의 [미션 올리기 + 대조] 입니다.")
    w.b("고성시험_결과보고서_20261211.hwpx, 고성시험_결과발표_20261211.pptx: 11/27 시험 분석과 프로그램(잔량 기반 판정, 3차원 계획, 신뢰수준, 외삽 근거) 결과입니다.")
    w.h2("2. 시연 이후 추가한 것")
    w.b("3차원 계획: 장애물에 높이를 넣으면 옆으로 돌기와 위로 넘기를 모두 계산해 배터리가 적게 드는 고도를 고릅니다 (예시: 4 m 로 A 를 넘어 소모 10 % 감소).")
    w.b("신뢰수준 · 현장 기상: 계획할 때 출발점의 지금 바람을 자동으로 받고, 모델 오차와 바람 불확실성을 합친 소모 상한(기본 95 %)으로 판정합니다.")
    w.h2("3. 바람 정보에 대해 (질문 회신)")
    w.b("바람 효과는 11/27 에도 측정됐습니다. 뒷바람 구간의 전류가 직선 왕복 5회 모두 8–13 % 높았습니다. 다만 그날 경로가 회피 확인용으로 짧아(편도 20–40 m) 총 소모에서는 0.2 %p 이하로 묻혔습니다.")
    w.b(f"한 방향 편도 비행에서는 거리에 비례해 커져 약 {a5} m (바람 5 m/s, 95 % 구간 {l5[0]:.0f}–{l5[1]:.0f} m) 부터 배터리 1 %p, 1 km 에서 약 3 %p 입니다. 과제가 대상으로 하는 수 km 임무에서 의미가 있는 크기입니다.")
    w.b("실시간 바람이 아니므로 신뢰수준 여유로 반영했고, 11/27 범위를 벗어난 긴 경로는 '외삽' 으로 표시합니다 (근거: 보고서 7-4).")
    w.h2("4. 부탁드리는 것")
    w.b("긴 경로 시험: 편도 500 m 이상(권장 1 km)을 맞바람·뒷바람 방향으로 각 3회. 어려우면 활주로 180 m 직선 왕복 5회(5 m/s 와 3 m/s)와 풍속계 기록 (보고서 7-6).")
    w.b("시운전: 자가점검 결과와, 가능하면 프로펠러를 뗀 X650 지상 연결(점검 · 미션 올리기 + 대조) 결과. 실기체 연결과 비행은 아직 확인하지 못했습니다.")
    w.b("자료: 활주로 꼭짓점 RTK 좌표, 장애물 높이와 현재 RTL_ALT, 11/27 .waypoints 파일, 여유거리 1 m 의 기준(기체 중심 / 끝)")
    w.b("화상회의: 12/14–18 중 [날짜 / 시간] 이 가능합니다.")
    w.p("감사합니다. 한국전자기술연구원 [이름] 드림")
    w.finish()
    rep = doc.validate()
    if rep.issues:
        raise SystemExit(f"검증 실패: {rep.issues}")
    doc.save_to_path(str(out))
    print("저장:", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT.parent / "업체메일_20261211.hwpx"))
    build(Path(ap.parse_args().out))
