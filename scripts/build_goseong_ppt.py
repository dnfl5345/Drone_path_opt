"""고성 X650 비행시험(2026-11-27) 분석 및 현장 경로 계획 프로그램 발표자료 (업체 전달용, PPTX).

    PYTHONPATH=src python scripts/build_goseong_ppt.py [템플릿.pptx] [출력.pptx]

보고서(scripts/build_goseong_report_hwpx.py)와 같은 구성. 서식은 사업 발표자료(scripts/build_business_ppt.py)와 같고,
템플릿은 기본값으로 docs/drone_soc_business_talk.pptx 의 표지·머리말·마지막 장을 재사용한다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_business_ppt import (BOX, GRAY, INK, NAVY, ORANGE, WHITE, X0, Deck, MSO_ANCHOR, PP_ALIGN, arrow, box,  # noqa: E402
                                box_text, head, items, normalize_partnames, notes, picture, section_tag, source, stat,
                                table, textbox)
from build_ppt import FIG, ROOT  # noqa: E402

RES = ROOT / "results"
GUIDE = RES / "figures" / "guide"
PKG = "현장경로계획_시운전_20261207"


def img(name, width=1800):
    """안내서 캡처(2800 px PNG)를 발표자료용 JPEG 로 줄인다 (파일 크기)."""
    import tempfile
    from PIL import Image
    out = Path(tempfile.gettempdir()) / f"goseong_ppt_{name}.jpg"
    im = Image.open(GUIDE / (name + ".png")).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    im.save(out, "JPEG", quality=88)
    return out


def J(name):
    return json.loads((RES / name).read_text(encoding="utf-8"))


def build(template: str, out: str) -> None:
    HG = J("hex_hybrid_gain.json")
    K = J("E17_stats_x650.json")["cases"]
    ok = sum(K[c]["conf"]["success"] for c in ("real", "obs"))
    n = sum(K[c]["conf"]["approved"] for c in ("real", "obs"))
    rate = f"{ok / n * 100:.1f}"
    hex_pct = f"{HG['better'] / HG['n'] * 100:.0f}"

    D = Deck(template)
    D.set_title_page(["고성 X650 비행시험 분석 및", "현장 경로 계획 프로그램"], "2026. 12.")

    # ── 목차 ──
    s = D.content("목차")
    chapters = [
        ("1", "11/27 비행 자료 검토", "기체 정정 · 금지구역 이격 · 비행 제어기 설정"),
        ("2", "바람 분석", "기상 자료와 기체 자세로 추정 · 전류와 배터리 예측"),
        ("3", "안전여유 확보율 (X650 기준)", "정량 목표 재산정"),
        ("4", "현장 경로 계획 프로그램과 시운전", "입출력 · 안전 기준 · 육각형 격자 · 3차원 재생 · 기체 연결 · 시운전 패키지"),
        ("5", "요청 사항과 일정", "시운전 결과 회신 · 12/11 전달 · 12/14–18 화상회의"),
    ]
    for i, (no, t, sub) in enumerate(chapters):
        y = 1.2 + 1.12 * i
        b = box(s, 1.4, y, 0.85, 0.85, fill=NAVY, shadow=False)
        box_text(b, [[(no, {"size": 26, "color": WHITE})]], align=PP_ALIGN.CENTER)
        textbox(s, 2.5, y + 0.02, 9.5, 0.45, [t], size=21, color=INK)
        textbox(s, 2.5, y + 0.47, 9.5, 0.36, [sub], size=13, bold=False, color=GRAY)

    # ── 요약 ──
    s = D.content("요약")
    stat(s, X0, 1.1, 2.9, 1.45, "업체 경로 실제 최소 이격", "0.73–0.95 m", "여유 1 m 안으로 진입 (4회)", dark=True)
    stat(s, X0 + 3.08, 1.1, 2.9, 1.45, "현장 모드 경로 이격", "2.07 m", "경로 이탈 빼도 1.69 m 이상")
    stat(s, X0 + 6.16, 1.1, 2.9, 1.45, "안전여유 확보율 (X650)", f"{rate} %", f"{ok}/{n}, 목표 95 %")
    stat(s, X0 + 9.24, 1.1, 2.9, 1.45, "배터리 예측 오차", "평균 3.8 %", "11/27 자동비행 9회")
    head(s, X0, 2.85, "주요 결과", w=12)
    items(s, X0, 3.3, 12.15, 3.6, [
        ("기체 정정: ", "시험 기체를 DJI Matrice 4T 에서 Holybro X650 (3.8 kg) 으로 정정, 11/27 로그로 배터리 모델을 새로 맞춤"),
        ("자료 검토: ", "비행 횟수·시간·배터리·RTK 는 결과 요약과 일치. 회피 비행 4회 모두 여유 1 m 안으로 들어감"),
        ("바람: ", "기록이 없어 기상 자료와 기체 자세로 추정 (남서풍 3–4.5 m/s, 오후 돌풍 약 11 m/s). 북쪽 구간 전류 증가의 원인"),
        ("경로 프로그램: ", "JSON 입력 → X650 .waypoints · 예상 배터리 · 지오펜스. 명령줄과 HTTP API 로 MAaaS 에서 호출"),
        ("육각형 격자: ", f"경로 후보로 추가하여 활주로 배치 {hex_pct} % 에서 비행 시간 {HG['gain_median_when_better']:.1f} % 단축"),
        ("시운전: ", "설치 없이 도는 시운전 패키지 먼저 전달 → 귀사 PC·기체 지상 점검 결과 회신 → 12/11 전달"),
    ], size=15, gap=7)
    notes(s, "요약입니다. 업체 경로는 여유 1 m 선 위에 경로점을 둬서 실제로는 1 m 안으로 들어갔고, 현장 모드는 경로 이탈과 기체 반경까지 더해 2 m 이상 띄웁니다.")

    # ── 1. 자료 검토 ──
    s = D.content("1-1. 기체 정정과 받은 자료")
    section_tag(s, "1. 11/27 비행 자료 검토")
    head(s, X0, 1.05, "기체 정정")
    table(s, X0, 1.45, 12.15, [
        ["구분", "기존 보고서", "정정"],
        ["시험 기체", "DJI Matrice 4T", "Holybro X650 (ArduCopter)"],
        ["이륙 중량 · 배터리", "사양값", "실측 3.8 kg · 6S 10000 mAh"],
        ["호버 전력", "제원 추정 392 W (약 25 % 낮음)", "11/27 로그 실측 약 509 W"],
    ], [2.4, 4.6, 5.15], row_h=0.46, head_size=13, body_size=12.5, highlight=(3,))
    head(s, X0, 3.55, "분석한 자료")
    table(s, X0, 3.95, 12.15, [
        ["자료", "내용"],
        ["비행 로그", "ArduCopter BIN 로그 11회 (자동비행 9회, 수동 2회)"],
        ["영상 · 결과 요약", "비행 영상, 11/27 고성비행시험 결과 요약"],
        ["외부 자료", "Open-Meteo 과거 기상 자료 (15분 간격 지상 10 m 바람), ERA5 재분석, Esri 위성 영상"],
    ], [2.4, 9.75], row_h=0.46, head_size=13, body_size=12.5)
    items(s, X0, 5.95, 12.15, 0.8, ["결과 요약과 일치: 비행 횟수, 비행 시간, 배터리 사용량 (B01 3,065 mAh, B02 4,173 mAh), 속도, 자동비행 RTK Fixed"], size=14)

    s = D.content("1-2. 금지구역 이격")
    section_tag(s, "1. 11/27 비행 자료 검토")
    head(s, X0, 1.05, "회피 비행의 금지구역 최소 거리")
    table(s, X0, 1.45, 5.9, [
        ["비행", "결과 요약", "로그 분석", "계획 이격"],
        ["F05", "0.7 m", [("0.73 m", {"bold": True, "color": ORANGE})], "1.00 m"],
        ["F07", "1.0 m", [("0.95 m", {"bold": True, "color": ORANGE})], "1.00 m"],
        ["F08", "0.9 m", [("0.92 m", {"bold": True, "color": ORANGE})], "1.00 m"],
        ["F09", "0.9 m", [("0.77 m", {"bold": True, "color": ORANGE})], "1.00 m"],
    ], [1.0, 1.6, 1.6, 1.7], row_h=0.44, head_size=13, body_size=12.5, aligns=[PP_ALIGN.CENTER] * 4)
    head(s, X0, 3.8, "원인")
    items(s, X0, 4.2, 5.9, 2.6, [
        "경로점이 여유 1 m 선 위에 정확히 놓임",
        "실제 비행은 계획 경로에서 최대 0.38 m 벗어남",
        "기체 반경(약 0.5 m)도 있어 여유를 지킬 수 없는 계획",
        "F09 는 결과 요약의 0.9 m 가 아니라 0.77 m",
    ], size=14, gap=6)
    picture(s, FIG / "F40_field_goseong.png", 6.75, 1.05, w=6.0, h=5.75)
    source(s, "그림: 왼쪽 F07–F09 배치의 업체 경로와 현장 모드 경로, 오른쪽 활주로 무작위 배치 예")
    notes(s, "네 번 모두 1 m 여유 안으로 들어갔습니다. 계획 자체가 여유 선 위에 경로점을 둔 것이라 비행 오차와 기체 크기를 감당할 수 없었습니다.")

    s = D.content("1-3. 비행 제어기 설정과 확인 요청")
    section_tag(s, "1. 11/27 비행 자료 검토")
    head(s, X0, 1.05, "로그에 기록된 안전 관련 설정")
    table(s, X0, 1.45, 12.15, [
        ["파라미터", "값", "의미"],
        ["FENCE_ENABLE", "0", "지오펜스 꺼짐"],
        ["BATT_LOW_MAH, BATT_CRT_MAH", "0, 0", "배터리 저용량 보호 동작 없음"],
        ["EKF 바람 추정", "비행 내내 0", "바람 기록 없음 (EK3_DRAG_BCOEF 미설정으로 추정)"],
    ], [4.0, 2.0, 6.15], row_h=0.48, head_size=13, body_size=12.5, highlight=(1, 2))
    head(s, X0, 3.65, "확인 요청")
    items(s, X0, 4.05, 12.15, 2.8, [
        "F10 은 금지구역 A 위를 지나감. 구역을 해제한 의도된 비행이었는지 확인",
        "F05 의 경로가 F07–F09 와 다름 (결과 요약에는 같은 경로로 되어 있음)",
        "수동 비행 2회는 RTK Fixed 가 아닌 상태 (GPS 상태 4) 로 기록됨",
        "전달 자료에 .waypoints 파일이 없음. 시험에 쓴 미션 파일을 받으면 계획 경로와 대조",
    ], size=15, gap=8)

    # ── 2. 바람 ──
    s = D.content("2-1. 바람 추정")
    section_tag(s, "2. 바람 분석")
    head(s, X0, 1.05, "두 가지 방법")
    items(s, X0, 1.45, 12.15, 0.9, [
        ("기상 자료: ", "Open-Meteo 과거 자료 (시험장 위치, 15분 간격) 를 비행 고도로 환산, ERA5 로 풍향 확인"),
        ("기체 자세: ", "정상 비행에서 기체가 기운 방향·크기와 공기저항의 균형으로 비행마다 바람 추정"),
    ], size=14, gap=4)
    table(s, X0, 2.45, 12.15, [
        ["비행", "시각", "자세 추정", "기상 자료 (비행 고도)"],
        ["F01–F04", "10:45–11:25", "3.9–6.7 m/s, 194–208°", "4.1–4.3 m/s, 228–230°"],
        ["F05, F07", "14:27–14:50", "1.8 / 0.8 m/s", "4.5 / 3.8 m/s (돌풍 10–11 m/s)"],
        ["F08–F10", "14:57–15:10", "2.7–3.8 m/s, 170–215°", "3.1–3.9 m/s, 231°"],
    ], [1.8, 2.0, 4.0, 4.35], row_h=0.42, head_size=13, body_size=12.5, aligns=[PP_ALIGN.CENTER] * 4)
    picture(s, FIG / "F42_wind_x650_1127.png", X0, 4.25, w=8.3, h=2.6)
    items(s, 9.1, 4.35, 3.65, 2.5, [
        "풍향은 두 방법 모두 남남서~남서풍",
        "돌풍이 센 오후 F05, F07 은 풍속 차이가 커서 오차가 클 수 있음",
    ], size=13.5, gap=8)
    source(s, "풍향은 불어오는 방향 · 그림: 풍속, 바람 벡터, 순항 전력과 속도")

    s = D.content("2-2. 바람과 전류, 배터리 예측")
    section_tag(s, "2. 바람 분석")
    head(s, X0, 1.05, "속도로 순항 전력을 설명하는 정도 (396점)")
    table(s, X0, 1.45, 5.9, [
        ["쓴 속도", "R²"],
        ["지면속도 (바람 무시)", "0.07"],
        ["기상 바람으로 구한 대기속도", "0.50"],
        ["자세로 추정한 바람으로 구한 대기속도", [("0.56", {"bold": True, "color": ORANGE})]],
    ], [4.5, 1.4], row_h=0.46, head_size=13, body_size=12.5, aligns=[PP_ALIGN.LEFT, PP_ALIGN.CENTER])
    items(s, X0, 3.55, 5.9, 3.0, [
        "X650 은 대기속도가 빠를수록 전력이 줄어듦 (전이 양력)",
        "뒷바람을 받는 북행 구간은 대기속도가 낮아 전류가 큼",
        "직선 왕복 5회 모두 북행 구간이 1.9–3.2 A (약 8 %) 높았음",
    ], size=13.5, gap=8)
    head(s, 6.85, 1.05, "배터리 예측 오차 (한 비행씩 빼고 예측)")
    table(s, 6.85, 1.45, 5.9, [
        ["구분", "바람 없음", "기상 바람"],
        ["편도 구간 평균", "4.9 %", [("4.0 %", {"bold": True, "color": ORANGE})]],
        ["편도 구간 90 % 지점", "9.3 %", [("7.7 %", {"bold": True, "color": ORANGE})]],
        ["왕복 임무 평균", "3.6 %", "4.6 %"],
    ], [2.7, 1.6, 1.6], row_h=0.46, head_size=13, body_size=12.5, aligns=[PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER])
    b = box(s, 6.85, 3.65, 5.9, 1.9, fill=BOX, shadow=False)
    box_text(b, [[("편도는 나아지고, 왕복은 효과가 상쇄되어 이득 없음", {"size": 14, "bold": False})],
                 [("→ 경로 프로그램에서 바람은 선택 입력", {"size": 14.5, "bold": True, "color": NAVY})]])
    notes(s, "바람을 넣으면 전류 변화가 설명됩니다. 다만 왕복 임무 전체로 보면 효과가 상쇄되어 예측이 좋아지지 않아 선택 입력으로 두었습니다.")

    # ── 3. 안전여유 확보율 ──
    s = D.content("3. 안전여유 확보율 (X650 기준)")
    section_tag(s, "3. 안전여유 확보율")
    stat(s, X0, 1.1, 3.6, 1.45, "평가항목 (95 % 신뢰 승인)", f"{rate} %", f"{ok}/{n}, 신뢰구간 96.9–99.5 %", dark=True)
    table(s, X0, 2.8, 5.9, [
        ["외란", "성공", "최저 종료"],
        ["실제 예보 오차", "165/165", "20.9 %"],
        ["예보 오차 + 이동 장애물", "161/165", "18.2 %"],
        ["(참고) M4T 같은 항목", "424/432 = 98.1 %", "–"],
    ], [2.6, 1.9, 1.4], row_h=0.44, head_size=12.5, body_size=12, aligns=[PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER])
    items(s, X0, 4.7, 5.9, 2.2, [
        "정의·시나리오는 계획서와 같고 기체만 X650 (216개 임무)",
        "실패 4건: 이동 장애물 회피로 종료 18.2–19.5 %, 비상착륙·침범 없음",
        "51개 (24 %) 는 출발 미승인 (바람 45, 경로 없음 6)",
        "11/27 자동비행 9회에 같은 판정 적용 시 9회 모두 예비 20 % 유지",
    ], size=12.5, gap=4)
    picture(s, FIG / "F41_kpi_reserve_x650.png", 6.75, 1.1, w=6.0, h=5.75)
    source(s, "전력 모델은 3–7 m/s, 3.8 kg, 11월 낮 비행으로 맞춤. 7 m/s 초과와 0.2 kg 탑재는 외삽")

    # ── 4. 현장 경로 계획 프로그램 ──
    s = D.content("4-1. 현장 경로 계획 프로그램 구성")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    bi = box(s, X0, 1.15, 3.6, 3.3, fill=BOX, shadow=False)
    box_text(bi, [[("입력 (JSON 1개)", {"size": 16, "color": NAVY})]] + [[(t, {"size": 13.5, "bold": False})] for t in
                  ["· 출발점, 목적지", "· 금지구역 다각형 + 여유거리", "· 비행 가능 구역", "· 최대 속도, 비행 고도",
                   "· 배터리 잔량, 착륙 예비 %", "· 왕복 / 편도", "· 바람 (선택)"]], anchor=MSO_ANCHOR.MIDDLE)
    arrow(s, 4.35, 2.5, 0.6, 0.55)
    bm = box(s, 5.1, 1.15, 3.2, 3.3, fill=NAVY, shadow=False)
    box_text(bm, [[("현장 모드", {"size": 18, "color": WHITE})],
                  [("dpo-field", {"size": 13, "bold": False, "color": WHITE})],
                  [("연속 좌표 경로 탐색", {"size": 12.5, "bold": False, "color": WHITE})],
                  [("+ 육각형 격자 후보", {"size": 12.5, "bold": False, "color": WHITE})],
                  [("X650 배터리 모델", {"size": 12.5, "bold": False, "color": WHITE})]], align=PP_ALIGN.CENTER)
    arrow(s, 8.45, 2.5, 0.6, 0.55)
    bo = box(s, 9.15, 1.15, 3.6, 3.3, fill=BOX, shadow=False)
    box_text(bo, [[("출력", {"size": 16, "color": NAVY})]] + [[(t, {"size": 13.5, "bold": False})] for t in
                  ["· X650 .waypoints (QGC WPL 110)", "· 예상 배터리, 상한 +8 %", "· 착륙 잔량, 비행 가능/불가",
                   "· 지오펜스 .plan", "· 경로점별 좌표·도달 시각", "· 금지구역 이격, 경고"]], anchor=MSO_ANCHOR.MIDDLE)
    head(s, X0, 4.75, "호출 방법", w=12)
    table(s, X0, 5.15, 12.15, [
        ["방식", "사용"],
        ["명령줄", "dpo-field plan 요청.json --out 출력폴더"],
        ["HTTP API (MAaaS)", "dpo-field serve --port 8766 → POST /api/field/plan (요청 JSON → 결과 JSON)"],
    ], [2.6, 9.55], row_h=0.44, head_size=12.5, body_size=12.5)
    source(s, "종료 코드 0 비행 가능, 1 배터리 판정 불가, 2 입력 오류·경로 없음 · 계산 시간 0.03–0.14 초 (활주로 배치)")

    s = D.content("4-2. 안전 기준과 배터리 모델")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    head(s, X0, 1.05, "금지구역에서 띄우는 거리")
    for i, (v, lab) in enumerate([("1.00 m", "여유거리"), ("0.50 m", "경로 이탈"), ("0.52 m", "기체 반경"), ("2.02 m", "계획 기준")]):
        x = X0 + i * 1.5
        b = box(s, x, 1.5, 1.35, 1.6, fill=NAVY if i == 3 else BOX, shadow=False)
        col = WHITE if i == 3 else INK
        box_text(b, [[(v, {"size": 17, "color": col})], [(lab, {"size": 10.5, "bold": False, "color": col})]], align=PP_ALIGN.CENTER)
        if i < 3:
            textbox(s, x + 1.33, 2.05, 0.2, 0.4, ["=" if i == 2 else "+"], size=16, color=INK, align=PP_ALIGN.CENTER)
    items(s, X0, 3.35, 5.9, 3.4, [
        "이탈 0.5 m: 11/27 최대 0.38 m · 반경: 휠베이스 절반 + 프롭",
        "모든 구간을 넓힌 영역과 교차 검사, 계획 뒤 다시 재서 어기면 오류",
        "F07–F09 배치: 이격 2.07 m, 최대 이탈을 빼도 1.69 m 이상",
        "목적지가 여유 안이면 가까운 가능 지점 제안 (11/27: 0.58 m 이동)",
    ], size=13, gap=8)
    head(s, 6.85, 1.05, "X650 배터리 모델 (11/27 자동비행 9회)")
    table(s, 6.85, 1.45, 5.9, [
        ["단계", "시간 모형", "소모율"],
        ["이륙", "0.94 s + 0.405 s/m × 고도", "22.1 A"],
        ["구간", "사다리꼴 가감속 1.37 m/s²", "21.1 A"],
        ["RTL·착륙", "11.65 s + 강하", "18.8 A"],
        ["지상", "", "10 mAh"],
    ], [1.3, 3.0, 1.6], row_h=0.44, head_size=12.5, body_size=12, aligns=[PP_ALIGN.CENTER, PP_ALIGN.LEFT, PP_ALIGN.CENTER])
    stat(s, 6.85, 3.85, 2.85, 1.35, "예측 오차 (한 비행씩 빼고)", "평균 3.8 %", "최대 7.7 %")
    stat(s, 9.9, 3.85, 2.85, 1.35, "출발 판정 상한", "예측 + 8 %", "착륙 예비 20 % 기본")
    items(s, 6.85, 5.4, 5.9, 1.4, ["검증 범위 3.8 kg, 3–7 m/s, 고도 3–15 m, 11월 낮. 범위 밖이면 경고"], size=13)

    s = D.content("4-3. 경로 탐색과 육각형 격자")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    head(s, X0, 1.05, f"활주로 무작위 배치 {HG['n']}개 비교 (중앙값, 이격 위반 0)", w=7)
    table(s, X0, 1.45, 6.6, [
        ["방식", "성공", "왕복 시간", "경로점"],
        ["가시성 그래프", "176", "1.000", "2"],
        ["육각형 0.5 m, 셀 중심 그대로", "170", [("1.63", {"bold": True, "color": ORANGE})], "29"],
        ["육각형 0.5 m + 펴기", "170", "1.001", "2"],
        ["육각형 1 m + 펴기", "156", "1.001", "2"],
        ["육각형 2 m + 펴기", "92", "1.000", "2"],
    ], [3.3, 1.0, 1.3, 1.0], row_h=0.38, head_size=12, body_size=11.5,
        aligns=[PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER, PP_ALIGN.CENTER])
    head(s, X0, 3.9, "11/27 F07–F09 배치 (3 m/s, 고도 3 m)", w=7)
    table(s, X0, 4.3, 6.6, [
        ["경로", "경로점", "왕복 시간", "최소 이격"],
        ["업체 계획", "3", "53.0 s", "1.00 m"],
        ["가시성 그래프", "3", "54.0 s", "2.07 m"],
        ["육각형 2 m + 펴기 (선택)", "2", "53.3 s", "2.07 m"],
    ], [3.0, 1.1, 1.3, 1.2], row_h=0.38, head_size=12, body_size=11.5, highlight=(3,),
        aligns=[PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER, PP_ALIGN.CENTER])
    b = box(s, 7.45, 1.1, 5.3, 1.45, fill=NAVY, shadow=False)
    box_text(b, [[(f"{HG['better']}/{HG['n']} 배치 ({hex_pct} %) 에서", {"size": 14, "bold": False, "color": WHITE})],
                 [(f"비행 시간 {HG['gain_median_when_better']:.1f} % 단축 (최대 {HG['gain_max']:.1f} %)", {"size": 18, "color": WHITE})]],
             align=PP_ALIGN.CENTER)
    picture(s, FIG / "F43_hex_field.png", 7.45, 2.7, w=5.3, h=2.3)
    items(s, 7.45, 5.1, 5.3, 1.8, [
        "셀 중심을 그대로 이으면 경로점이 많아 느림 → 반드시 펴기",
        "지오펜스·회랑 예약에도 활용 가능 (셀 펜스는 실제보다 넓음)",
    ], size=12.5, gap=5)
    notes(s, "육각형 격자만으로는 기존 방식보다 낫지 않지만, 후보로 더하면 일부 배치에서 꺾임이 적은 더 빠른 경로를 찾습니다. 그래서 둘 다 계산해 빠른 쪽을 고릅니다.")

    s = D.content("4-4. 3차원 재생")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    picture(s, RES / "video" / "x650_1127_F09_3d_mid.png", X0, 1.1, w=8.0, h=4.5)
    items(s, 8.85, 1.15, 3.9, 4.5, [
        "위성 지도 위에 실제 궤적 11개와 계획 경로·금지구역·바람을 재생",
        "같은 배치에서 현장 모드 경로의 예측 비행을 함께 재생",
        "F09 최소 이격: 실제 0.77 m, 예측 2.07 m",
        "녹화 영상 2개 (F09, F05) 별도 전달",
    ], size=14, gap=10)
    textbox(s, X0, 5.75, 8.0, 0.35, ["주황: 실제 궤적 (업체 경로), 하늘색: 현장 모드 예측 비행, 빨강: 금지구역"], size=12, bold=False, color=GRAY)
    source(s, "위성 영상의 활주로가 가정한 활주로 다각형과 거의 겹침. 영상 위치 오차가 수 m 일 수 있어 측량 좌표 필요")

    # ── 4-5 ~ 4-7. 기체 연결과 시운전 ──
    s = D.content("4-5. 기체 연결과 실시간 분석")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    picture(s, img("G16_live"), X0, 1.1, w=7.6, h=7.6 * 1640 / 2800)
    items(s, 8.4, 1.1, 4.35, 5.4, [
        ("연결: ", "텔레메트리(COM), 지상국이 넘겨주는 UDP, SITL, 모의 기체, 로그 재생"),
        ("점검: ", "GPS·출발점·배터리·안전 매개변수 판정 (읽기만)"),
        ("탑재: ", "미션·지오펜스를 올리고 기체에서 다시 받아 한 항목씩 대조 (시동 꺼진 상태만)"),
        ("실시간: ", "금지구역 이격(기체 끝), 경로 이탈, 소모 대 예측, 예상 착륙 잔량, GPS, 통신 — 경보 시 소리"),
        ("비행 후: ", "계획 대비 보고서, 기록 파일, 실측/예측 소모 비율"),
        ("검증: ", "11/27 F09 로그 재생에서 구역 A 경보 2회, 최소 이격 0.77 m — 로그 분석과 같음"),
    ], size=13, gap=8)
    textbox(s, X0, 5.6, 7.6, 0.35, ["모의 기체 리허설 화면 (경로 비행 중, 경보 없음)"], size=12, bold=False, color=GRAY)
    source(s, "기체를 조종하지 않음 (시동·이륙·모드 변경 명령 없음, 매개변수 읽기만). 실기체 연결은 시운전 지상 점검에서 확인 요청")
    notes(s, "같은 화면의 다섯 번째 탭입니다. 계획을 기체에 넣고 되읽어 대조하고, 비행 중에는 금지구역 이격과 배터리를 실시간으로 봅니다. 조종은 하지 않습니다.")

    s = D.content("4-6. 시운전 패키지")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    stat(s, X0, 1.1, 2.9, 1.4, "배포 파일", "36 MB", "압축 파일 1개 (zip)", dark=True, vsize=24)
    stat(s, X0 + 3.08, 1.1, 2.9, 1.4, "설치", "불필요", "압축 풀고 더블클릭", vsize=24)
    stat(s, X0 + 6.16, 1.1, 2.9, 1.4, "자가점검", "5/5 정상", "약 30초, 기체 연결 없음", vsize=24)
    stat(s, X0 + 9.24, 1.1, 2.9, 1.4, "설명서 (HWPX)", "7 + 23쪽", "시운전 안내서 · 사용 가이드", vsize=24)
    head(s, X0, 2.75, "구성", w=7)
    table(s, X0, 3.15, 7.0, [
        ["이름", "내용"],
        ["1_현장경로계획_실행.bat", "화면 열기 (브라우저)"],
        ["2_자가점검.bat", "환경 · 계획 · 모의 기체 · 로그 재생 · COM 확인"],
        ["3_명령창.bat", "명령줄 (plan / fly / replay)"],
        ["설명서\\", "시운전 안내서, 사용 가이드"],
        ["예제\\", "요청 JSON, F09 로그, API 호출 예"],
        ["app\\, python\\", "프로그램과 실행 환경 (다른 Python 과 분리)"],
    ], [2.7, 4.3], row_h=0.4, head_size=12, body_size=11.5, aligns=[PP_ALIGN.LEFT, PP_ALIGN.LEFT])
    head(s, 7.7, 2.75, "자가점검 결과 (예)", w=5)
    con = box(s, 7.7, 3.15, 5.05, 2.85, fill=NAVY, shadow=False)
    box_text(con, [[(t, {"size": 10.5, "bold": False, "color": WHITE})] for t in [
        "[1] 실행 환경 → 정상",
        "[2] 경로 계획 (예시) → 정상  비행 가능, 0.09 s",
        "[3] 모의 기체 리허설 → 정상",
        "     미션 8항목 · 지오펜스 대조 정상, 경보 0",
        "[4] F09 로그 재생 → 정상  0.77 m",
        "[5] 텔레메트리 포트 → 정상",
        "결과: 5/5 정상",
    ]], anchor=MSO_ANCHOR.MIDDLE)
    source(s, "Windows 10/11 64비트 · 새로 압축을 푼 폴더, Python 이 설치되지 않은 조건에서 확인")
    notes(s, "12/11 정식 전달 전에 귀사 PC 에서 먼저 돌려 보실 수 있게 만든 패키지입니다. 설치가 필요 없고, 자가점검이 다섯 가지를 확인합니다.")

    s = D.content("4-7. 시운전 순서와 회신 요청")
    section_tag(s, "4. 현장 경로 계획 프로그램")
    table(s, X0, 1.1, 12.15, [
        ["단계", "할 일", "확인"],
        ["1", "2_자가점검.bat 실행", "결과 5/5 정상"],
        ["2", "예시 불러오기 → ▶ 경로 계획 → 파일 저장", "'비행 가능', .waypoints · .plan 저장"],
        ["3", "저장한 파일을 Mission Planner / QGC 에서 열기", "경로·지오펜스 모양이 화면과 같음"],
        ["4", "⑤ 비행 → 모의 기체 리허설 (정상, 고장 주입)", "점검 → 올리기·대조 → 보고서, 고장 시 경보"],
        ["5", "⑤ 비행 → 비행 로그 재생 (예제 F09)", "구역 A 경보, 최소 이격 0.77 m"],
        ["6", "실제 활주로·금지구역 RTK 좌표로 새 계획", "경로·판정이 현장 판단과 맞음"],
        [[("7", {"bold": True})], [("기체 지상 점검 (프로펠러 제거): 연결 → 점검 → 올리기·대조 → 지상국에서 확인", {"bold": True})], "연결·점검·대조 정상, 같은 미션"],
        ["8", "(선택) MAaaS 에서 HTTP API 호출", "JSON 요청 → 판정·.waypoints"],
    ], [0.8, 7.0, 4.35], row_h=0.4, head_size=12.5, body_size=12, highlight=(7,),
        aligns=[PP_ALIGN.CENTER, PP_ALIGN.LEFT, PP_ALIGN.LEFT])
    head(s, X0, 4.95, "회신 요청 (12/11 전, 어려우면 화상회의 전)", w=12)
    items(s, X0, 5.35, 12.15, 1.4, [
        "자가점검 결과 파일, 비행기록 폴더, 지상국 화면 캡처, 단계별 O/X 표(안내서 5장), 불편한 점·추가 요구",
        "실비행은 하지 않아도 됨 — 이 프로그램이 만든 미션의 확인 비행은 다음 시험에서 함께",
    ], size=13, gap=6)
    notes(s, "1–6단계는 사무실에서, 7단계는 프로펠러를 뗀 기체로 합니다. 특히 실기체 연결과 지상국에서 파일 여는 것은 저희가 확인하지 못한 부분이라 꼭 부탁드립니다.")

    # ── 5. 요청과 일정 ──
    s = D.content("5. 요청 사항과 일정")
    section_tag(s, "5. 요청 사항과 일정")
    head(s, X0, 1.05, "요청 사항")
    table(s, X0, 1.45, 12.15, [
        ["번호", "요청", "쓰임"],
        ["1", "활주로(비행 가능 구역) 네 꼭짓점의 RTK 좌표", "비행 가능 구역 입력"],
        ["2", "여유거리 1 m 의 기준 (기체 중심 / 기체 끝)", "안전 기준 확정 (현재 기체 끝)"],
        ["3", "다음 시험에서 지오펜스·배터리 보호 켜기, FENCE_ACTION 협의", "현장 안전"],
        ["4", "지상 풍속계 기록 (1분 이하 간격, 시각 포함), EKF 바람 추정 설정", "바람 추정 검증"],
        ["5", "11/27 시험에 쓴 .waypoints 파일", "계획 경로 대조"],
        ["6", "시운전 결과 (자가점검 결과, 비행기록 폴더, 지상국 화면 캡처, 의견)", "12/11 전달본에 반영"],
    ], [0.8, 7.6, 3.75], row_h=0.38, head_size=12.5, body_size=12)
    head(s, X0, 4.3, "일정")
    for i, (d, t) in enumerate([("12. 7.–11.", "시운전 (귀사) · 결과 회신"), ("12. 11.", "현장 경로 계획 프로그램 전달"),
                                ("12. 14.–18.", "화상회의: 시운전 결과 · 시연 · MAaaS 연동"),
                                ("다음 시험", "현장 모드 미션 확인 비행, 풍속계 기록")]):
        x = X0 + i * 3.09
        b = box(s, x, 4.75, 2.9, 1.45, fill=NAVY if i == 0 else BOX, shadow=False)
        col = WHITE if i == 0 else INK
        box_text(b, [[(d, {"size": 18, "color": col})], [(t, {"size": 13, "bold": False, "color": col})]], align=PP_ALIGN.CENTER)
    source(s, "제한: 현장 모드 미션은 아직 실비행 미확인 · 바람은 기상 모델과 기체 자세로 추정한 값")

    normalize_partnames(D.prs)
    D.prs.save(out)
    print("saved", out)


if __name__ == "__main__":
    tpl = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "docs" / "drone_soc_business_talk.pptx")
    out = sys.argv[2] if len(sys.argv) > 2 else str(ROOT.parent / "고성시험_분석발표_20261206.pptx")
    build(tpl, out)
