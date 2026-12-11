"""업체 방문 시연 체크리스트 (HWPX, 1쪽, 내부용): 현장 경로 계획 프로그램 시연 순서와 확인할 값.

    python scripts/build_demo_checklist_hwpx.py [--out ../시연_체크리스트_20261211.hwpx]

값은 2026-12-11 신뢰수준·현장 기상 반영 뒤의 계획 결과(예시 요청, ③ 바람 '모름', 신뢰수준 95 %)와 맞춘다.
현장 기상 자동으로 두면 그날 바람에 따라 소모·상한이 조금 달라진다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_final_report_hwpx as BF  # noqa: E402
from build_final_report_hwpx import ROOT, Writer  # noqa: E402

PKG = r"현장경로계획_시운전_20261207"
BOX = "□"


def build(out: Path) -> None:
    w = Writer()
    doc = w.doc
    # 1쪽에 맞추기: 표 칸 글자 9 pt · 줄 간격 135 % (Writer 기본은 표 글자 C_TBL · 줄 간격 160 %)
    BF.C_TBL = w.run("tbl9", base=BF.C_TBL, size=9)
    for k, al in (("cell_c", "CENTER"), ("cell_l", "LEFT")):
        w._para[k] = w.st.ensure_paragraph_format(base_para_pr_id="68", alignment=al, line_spacing_percent=135)

    w.center("현장 경로 계획 프로그램 시연 체크리스트", 15, bold=True)
    doc.paragraphs[0].add_page_hiding(header=True, footer=True, page_num=True)
    w.center("2026. 12. 11. 업체 방문 · 약 50분 · 폴더: D:\\drone flight algorithm", 9)

    w.table(
        "시연 전 준비",
        ["", "할 일", "확인"],
        [
            [BOX, PKG + "\\2_자가점검.bat", "6/6 정상"],
            [BOX, "1_현장경로계획_실행.bat (검은 창 닫지 않기) → 127.0.0.1:8766", "화면 열림"],
            [BOX, "고성시험_분석발표_20261206.pptx", "5 · 11 · 15–17장"],
            [BOX, "업체회신_첨부_20261206\\x650_1127_F09_3d.mp4", "재생됨"],
            [BOX, "USB: 현장경로계획_시운전_20261207.zip", "36 MB"],
        ],
        widths=[0.4, 4.8, 2.2], width_mm=158, font_pt=9, align=["C", "L", "L"],
    )

    w.table(
        "시연 순서",
        ["", "단계", "보여줄 것 · 조작", "확인할 값 · 말할 것"],
        [
            [BOX, "**1 문제 5분", "발표 5장 → F09 영상", "여유 1 m 선 위 경로점 + 이탈 0.38 + 반경 → 4회 모두 1 m 안 (F09 0.77 m)"],
            [BOX, "**2 기준 3분", "발표 11장", "1.00 + 0.50 + 0.52 = 2.02 m"],
            [BOX, "**3 계획 8분", "예시 불러오기 → ③ 바람 '모름' → ▶ 경로 계획 → ④", "비행 가능 · 52.4 s · 307 mAh (95 % 상한 338 = 모델 ±15 · 바람 ±7) · 잔량 91.6 % · A 2.43 / B 2.07 m · 목적지 0.58 m 이동"],
            [BOX, "**4 바꿔 보기 4분", "③ 신뢰수준 99 % · 바람 '현장 기상' / 잔량 ↓ / 구역 이동", "99 % 상한 355 · 기상 받으면 상한이 좁아짐 / '불가' 사유 (업체가 직접)"],
            [BOX, "**5 3차원 5분", "① 높이 A 2 · B 5 m → 계획 → 3D 보기", "3 m 돌기 306 (상한 338) / 4 m A 위로 275 (상한 302, 선택) / 7 m 316 (상한 347) mAh · RTL_ALT ≥ 7 m"],
            [BOX, "6 파일 2분", ".waypoints · .plan 저장", "QGC WPL 110 (Mission Planner · QGC)"],
            [BOX, "**7 기체 연결 7분", "⑤ 계획 없이 모의 기체 연결 → 점검 → 올리기·대조 → 이륙 (고장 '모두' 반복)", "RTK · 전압 · 신호 · tlog 저장 / 대조 일치 · 경보 0 / 고장 시 경보"],
            [BOX, "**8 배터리 3분", "⑤ 고장 '덜 충전된 배터리' → 점검 → '다시 계획'", "기체 100 % ↔ 전압 59 % 경고 → ③ 59 % 로 재계획"],
            [BOX, "9 로그 재생 3분", "⑤ 로그 재생 → 예제\\F09 BIN", "구역 A 경보 2회 · 0.77 m"],
            [BOX, "10 MAaaS 2분", "예제\\API_호출_예.txt", "POST /api/field/plan → 결과 JSON"],
            [BOX, "**11 정리 5분", "발표 15–17장", "패키지 전달 · 시운전 8단계 · 요청 6건"],
        ],
        widths=[0.4, 1.3, 2.5, 3.2], width_mm=158, font_pt=9, align=["C", "L", "L", "L"],
    )

    w.table(
        "질문 대비 · 받아 둘 것",
        ["", "솔직하게 말할 것", "", "받아 둘 것"],
        [
            [BOX, "실기체 연결 아직 (모의 기체 · 로그 재생만)", BOX, "활주로 네 꼭짓점 RTK 좌표"],
            [BOX, "지상국 파일 열기 → 업체 노트북에서 확인", BOX, "여유 1 m 기준 (중심 / 끝)"],
            [BOX, "표 수치는 바람 '모름' 기준 · 현장 기상 자동은 인터넷 필요", BOX, "11/27 .waypoints 파일"],
            [BOX, "조종 안 함 ('모의 기체 이륙'은 모의 전용)", BOX, "지오펜스 · 배터리 보호, FENCE_ACTION"],
            [BOX, "F09 3D 재생은 인터넷 필요 (계획 3D는 오프라인)", BOX, "풍속계 기록 · 시운전 회신 일정"],
            [BOX, "장애물 높이는 이륙 지면 기준 · 모델 3–15 m", BOX, "주변 장애물 높이 · 현재 RTL_ALT"],
        ],
        widths=[0.4, 3.7, 0.4, 2.9], width_mm=158, font_pt=9, align=["C", "L", "C", "L"],
    )

    w.finish()
    rep = doc.validate()
    if rep.issues:
        raise SystemExit(f"검증 실패: {rep.issues}")
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save_to_path(str(out))
    print("저장:", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT.parent / "시연_체크리스트_20261211.hwpx"))
    build(Path(ap.parse_args().out))
