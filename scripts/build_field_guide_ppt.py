"""현장 경로 계획 프로그램 사용 가이드 발표자료 (업체 전달용, PPTX).

    python scripts/capture_field_guide.py                         # 화면 캡처 먼저 (results/figures/guide/)
    PYTHONUTF8=1 python scripts/build_field_guide_ppt.py [템플릿.pptx] [출력.pptx]

내용은 사용 가이드 보고서(scripts/build_field_guide_hwpx.py)와 같다. 서식·템플릿은 scripts/build_goseong_ppt.py 와 같음.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_business_ppt import (BOX, GRAY, INK, NAVY, WHITE, X0, Deck, MSO_ANCHOR, PP_ALIGN, arrow, box,  # noqa: E402,F401
                                box_text, code, head, items, normalize_partnames, notes, picture, section_tag, source,
                                table, textbox)
from build_ppt import ROOT  # noqa: E402

G = ROOT / "results" / "figures" / "guide"
TMP = Path(tempfile.mkdtemp(prefix="fieldguide_ppt_"))


def img(name, width=1800):
    """캡처(2800 px PNG)를 발표자료용 JPEG 로 줄인다 (파일 크기)."""
    out = TMP / (name + ".jpg")
    im = Image.open(G / (name + ".png")).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    im.save(out, "JPEG", quality=88)
    return out


def shot(s, name, steps, tag, note=None, x_txt=8.4, pic_w=7.6):
    """왼쪽 화면 캡처 + 오른쪽 따라 하기 단계."""
    section_tag(s, tag)
    picture(s, img(name), X0, 1.1, w=pic_w, h=pic_w * 1640 / 2800)
    items(s, x_txt, 1.1, 12.8 - x_txt, 5.6, steps, size=14, gap=10)
    if note:
        source(s, note)


def build(template: str, out: str) -> None:
    D = Deck(template)
    D.set_title_page(["현장 경로 계획 프로그램", "사용 가이드"], "2026. 12.")

    # ── 목차 ──
    s = D.content("목차")
    chapters = [
        ("1", "개요", "화면 구성 · 작업 순서"),
        ("2", "설치와 실행", "필요한 것 · 설치 · 실행 파일"),
        ("3", "화면별 사용법", "① 구역 · ② 출발·목적지 · ③ 비행 조건 · ④ 결과·저장"),
        ("4", "지상국에서 미션 올리기", "Mission Planner · QGroundControl · 비행 제어기 설정"),
        ("5", "⑤ 비행 — 기체 연결과 실시간 분석", "연결 · 점검 · 미션 탑재·대조 · 실시간 경보 · 비행 후 보고서 · 로그 재생"),
        ("6", "점검표와 문제 해결", "비행 전 점검 · 자주 나오는 메시지 · MAaaS API"),
    ]
    for i, (no, t, sub) in enumerate(chapters):
        y = 1.1 + 0.97 * i
        b = box(s, 1.4, y, 0.78, 0.78, fill=NAVY, shadow=False)
        box_text(b, [[(no, {"size": 24, "color": WHITE})]], align=PP_ALIGN.CENTER)
        textbox(s, 2.45, y - 0.02, 9.8, 0.45, [t], size=20, color=INK)
        textbox(s, 2.45, y + 0.42, 9.8, 0.36, [sub], size=12.5, bold=False, color=GRAY)

    # ── 1. 개요 ──
    s = D.content("1-1. 무엇을 하는 프로그램인가")
    section_tag(s, "1. 개요")
    picture(s, img("G00_layout"), X0, 1.05, w=8.05, h=4.75)
    table(s, 8.85, 1.05, 3.9, [
        ["번호", "영역"],
        ["1", "상단 버튼 (예시·열기·저장·▶ 경로 계획)"],
        ["2", "배경 지도 바꾸기 · 전체 보기"],
        ["3", "지도: 그리기·찍기·경로 표시"],
        ["4", "단계 탭 ① → ⑤"],
        ["5", "판정 (가능·불가·입력 바뀜)"],
        ["6", "서버 연결 · 자동 저장"],
    ], [0.7, 3.2], row_h=0.5, head_size=12, body_size=11.5, aligns=[PP_ALIGN.CENTER, PP_ALIGN.LEFT])
    items(s, X0, 5.95, 12.15, 0.9, [
        "지도에 금지구역·활주로를 넣고 출발·목적지를 찍으면, 금지구역을 안전하게 피하는 가장 빠른 경로와 X650 배터리 소모를 계산하고 미션 파일로 저장",
    ], size=14)
    notes(s, "화면은 왼쪽 지도와 오른쪽 단계 탭으로 되어 있습니다. 탭을 1번부터 4번까지 차례로 채우고 위의 주황 버튼을 누르면 됩니다.")

    s = D.content("1-2. 작업 순서")
    section_tag(s, "1. 개요")
    steps = [("①", "구역", "활주로 ·\n금지구역"), ("②", "출발·목적지", "지도에서\n찍기"), ("③", "비행 조건", "속도·고도·\n배터리"),
             ("▶", "경로 계획", "1초 안에\n결과"), ("④", "결과·저장", "판정 확인 ·\n파일 저장"), ("⑤", "비행", "탑재·대조 ·\n실시간 분석"),
             ("", "보고서", "착지 후\n자동")]
    bw, gap = 1.5, 0.27
    for i, (n, t, sub) in enumerate(steps):
        x = X0 + i * (bw + gap)
        b = box(s, x, 1.5, bw, 1.9, fill=NAVY if i == 3 else BOX, shadow=False)
        col = WHITE if i == 3 else INK
        rows = ([[(n, {"size": 20, "color": col})]] if n else []) + [[(t, {"size": 15, "color": col})]] + \
            [[(ln, {"size": 11.5, "bold": False, "color": col})] for ln in sub.split("\n")]
        box_text(b, rows, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        if i < len(steps) - 1:
            arrow(s, x + bw + 0.04, 2.3, gap - 0.08, 0.3)
    head(s, X0, 3.8, "처음이라면", w=12)
    items(s, X0, 4.2, 12.15, 2.6, [
        "상단 '예시 불러오기' → '▶ 경로 계획' 을 눌러 11/27 F07–F09 배치로 결과 화면까지 한 번 따라 해 보기",
        "입력은 브라우저에 자동 저장되어 창을 닫았다 열어도 남음. '새로 시작' 으로 모두 지움",
        "계획 뒤 입력을 바꾸면 저장 버튼이 잠김 → 다시 '▶ 경로 계획' (잘못된 미션 저장 방지)",
    ], size=15, gap=8)

    # ── 2. 설치와 실행 ──
    s = D.content("2. 설치와 실행")
    section_tag(s, "2. 설치와 실행")
    head(s, X0, 1.05, "필요한 것")
    table(s, X0, 1.45, 5.9, [
        ["항목", "내용"],
        ["PC", "Windows 10/11 노트북"],
        ["Python", "3.10 이상 (설치 시 PATH 추가)"],
        ["브라우저", "Edge 또는 Chrome"],
        ["인터넷", "위성 지도 배경에만 필요"],
    ], [1.5, 4.4], row_h=0.44, head_size=12.5, body_size=12)
    head(s, 6.85, 1.05, "설치 (처음 한 번)")
    items(s, 6.85, 1.45, 5.9, 0.6, ["프로그램 폴더를 PC 에 복사하고 폴더에서 명령 프롬프트 실행"], size=13)
    code(s, 6.85, 2.15, 5.9, ["pip install .[mavlink]    (⑤ 비행: 기체 연결 포함)"], size=13)
    head(s, 6.85, 2.75, "실행")
    items(s, 6.85, 3.15, 5.9, 1.6, [
        "'현장경로계획_실행.bat' 더블클릭 → 브라우저에 화면이 열림",
        "안 열리면 주소창에 http://127.0.0.1:8766/",
        "검은 명령 창은 쓰는 동안 닫지 않음",
    ], size=13, gap=5)
    head(s, X0, 4.0, "명령으로 실행할 때")
    table(s, X0, 4.4, 12.15, [
        ["명령", "뜻"],
        ["dpo-field serve --open", "화면 + API 서버를 켜고 브라우저를 엶 (127.0.0.1:8766)"],
        ["dpo-field serve --port 8800", "8766 을 다른 프로그램이 쓰고 있을 때"],
        ["dpo-field serve --host 0.0.0.0", "같은 망의 다른 PC·태블릿에서 접속 (방화벽 허용 필요)"],
    ], [4.2, 7.95], row_h=0.44, head_size=12.5, body_size=12, first_col_center=False)

    # ── 3. 화면별 ──
    tag = "3. 화면별 사용법"
    s = D.content("3-1. ① 구역 — 예시 불러오기")
    shot(s, "G02_zones", [
        ("예시 불러오기: ", "11/27 F07–F09 배치 (금지구역 A·B, 출발·목적지, 추정 활주로)"),
        ("초록 선: ", "비행 가능 구역 (활주로)"),
        ("빨간 면: ", "금지구역 (목록에서 이름·여유 수정)"),
        "예시 활주로는 비행 방향으로 추정한 위치. 실제 사용 전 RTK 꼭짓점으로 교체",
    ], tag)

    s = D.content("3-2. ① 구역 — 금지구역 그리기")
    shot(s, "G03_draw", [
        "'＋ 금지구역 그리기' → 지도 위에 주황 안내 띠",
        "금지구역 모서리를 차례로 누름 (점선으로 모양 표시)",
        "잘못 찍은 점: Backspace",
        "'완료' 또는 마지막 점 더블클릭 → 목록에 A, B, C … 로 추가",
        "그만두기: '취소' 또는 Esc",
    ], tag)

    s = D.content("3-3. ① 구역 — 이름·여유거리·꼭짓점 고치기")
    shot(s, "G04_zone_added", [
        "목록에서 이름·여유거리(m)를 바로 수정",
        "'꼭짓점 편집' (또는 지도에서 구역 클릭) → 흰 네모를 끌어 옮김",
        "'삭제' 로 구역 지움",
        ("계획 거리 = ", "여유거리 + 경로 이탈 0.5 m + 기체 반경 0.52 m (기본 2.02 m)"),
    ], tag)

    s = D.content("3-4. ① 구역 — RTK 좌표로 입력")
    shot(s, "G05_paste", [
        "'좌표로 입력' 칸: 한 줄에 '위도, 경도' 하나",
        "엑셀의 위도·경도 두 열을 그대로 복사해도 됨",
        "'금지구역으로 추가' 또는 '비행 가능 구역으로 설정'",
        "위도·경도 순서가 바뀌면 범위 검사에서 알려 줌",
        ("비행 가능 구역: ", "없으면 제한 없이 계획. 있으면 경계에서 1.02 m 안쪽으로만"),
    ], tag)

    s = D.content("3-5. ② 출발·목적지")
    shot(s, "G06_points", [
        "'지도에서 찍기' → 지도를 한 번 누름 (파란 S, 빨간 G)",
        "표시를 끌어서 옮기거나 위도·경도 칸에 RTK 좌표 입력",
        ("왕복 / 편도: ", "돌아와 RTL / 목적지 착륙"),
        ("자동 옮김: ", "목적지가 금지구역 여유 안이면 가장 가까운 가능 지점으로 옮겨서 계획"),
        "출발점에서 2 km 안만 계획",
    ], tag)

    s = D.content("3-6. ③ 비행 조건")
    section_tag(s, tag)
    picture(s, img("G07_conditions"), X0, 1.05, w=5.4, h=3.2)
    table(s, 6.2, 1.05, 6.55, [
        ["항목", "범위", "설명"],
        ["최대 속도", "1–10 m/s", "실측 3–7 m/s"],
        ["비행 고도", "2–30 m", "이륙점 기준, 실측 3–15 m"],
        ["비행 방식", "왕복/편도", "RTL / 목적지 착륙"],
        ["현재 잔량", "% 또는 mAh", "mAh 가 우선"],
        ["착륙 시 예비", "%", "상한 소모 후 이 값 이상이면 가능"],
        ["바람 (선택)", "풍속·풍향·돌풍", "불어오는 방향 (북 0°, 동 90°)"],
        ["경로 이탈 여유", "0.5 m", "11/27 최대 이탈 0.38 m"],
        ["기체 반경", "0.52 m", "X650 프로펠러 끝"],
        ["육각형 격자", "켬 (권장)", "더 빠른 경로 후보"],
    ], [1.65, 1.6, 3.3], row_h=0.42, head_size=12, body_size=11.5)
    items(s, X0, 4.55, 5.4, 2.2, [
        "실측 범위 밖이면 계획은 하되 결과의 '주의' 에 배터리 예측이 외삽이라고 표시",
        "배터리 모델: 11/27 자동비행 9회로 맞춤 (평균 오차 3.8 %)",
    ], size=13, gap=6)

    s = D.content("3-7. ④ 결과 — 경로 계획과 판정")
    shot(s, "G09_result", [
        "상단 '▶ 경로 계획' → 지도에 파란 경로와 경로점 번호",
        ("판정: ", "상한(+8 %) 소모 후 잔량 ≥ 예비 % 이면 '비행 가능'"),
        ("금지구역과의 거리: ", "계획 경로와 경계의 최소 거리. 모두 ✔ 여야 함"),
        ("빨간 점선: ", "금지구역 + 여유거리 (지오펜스 선)"),
        ("주의: ", "범위 밖 조건·짧은 구간·목적지 이동"),
    ], tag)

    s = D.content("3-8. ④ 결과 — 파일 저장")
    section_tag(s, tag)
    picture(s, img("G10_files", width=860), X0, 1.05, w=3.2, h=5.75)
    table(s, 4.1, 1.05, 8.65, [
        ["버튼", "파일", "쓰는 곳"],
        ["미션 .waypoints", "<이름>.waypoints", "Mission Planner·QGC 에서 열어 기체에 올림"],
        ["지오펜스 .plan", "<이름>_fence.plan", "QGroundControl 지오펜스 (금지구역 + 여유, 활주로)"],
        ["경로점 .csv", "<이름>.csv", "경로점 좌표·도달 시각, 비행 기록과 비교"],
        ["결과 .json", "<이름>_result.json", "판정·소모·거리와 입력 전체 (기록 보관)"],
    ], [1.9, 2.35, 4.4], row_h=0.5, head_size=12.5, body_size=12)
    items(s, 4.1, 3.85, 8.65, 2.9, [
        "파일 이름은 field_날짜_시각 으로 채워지며 바꿀 수 있음",
        "브라우저의 다운로드 폴더에 저장됨",
        "미션 구성: 홈 → 이륙 → 속도 변경 → 경로점 → RTL (편도는 착륙). 11/27 미션과 같은 구성",
        "아래 경로점 표: 번호·좌표·구간 길이·이륙 후 도달 시각",
    ], size=14, gap=8)

    s = D.content("3-9. ④ 결과 — 목적지 오류와 입력 변경")
    section_tag(s, tag)
    picture(s, img("G08_error"), X0, 1.05, w=7.2, h=4.25)
    picture(s, img("G11_stale", width=860), 8.0, 1.05, w=4.75, h=4.25)
    items(s, X0, 5.45, 7.2, 1.4, [
        "목적지가 여유 안이면 가장 가까운 가능 지점을 제안",
        "'목적지를 이 지점으로 옮기기' → 바로 다시 계획 (11/27 목적지는 0.58 m 이동)",
    ], size=13, gap=4)
    items(s, 8.0, 5.45, 4.75, 1.4, [
        "계획 뒤 입력을 바꾸면 회색으로 바뀌고 저장이 잠김",
        "다시 '▶ 경로 계획' 으로 풀림",
    ], size=13, gap=4)

    s = D.content("3-10. 인터넷이 없을 때")
    shot(s, "G12_nobase", [
        "배경을 '배경 없음' 으로 → 구역·경로만 표시",
        "계획과 파일 저장은 인터넷 없이 됨",
        ("미리 준비: ", "사무실에서 구역을 넣고 '요청 저장' → 현장에서 '요청 열기'"),
        "요청 파일 = 명령줄·API 요청 JSON",
    ], tag)

    # ── 4. 지상국 ──
    s = D.content("4. 지상국에서 미션 올리기")
    section_tag(s, "4. 지상국에서 미션 올리기")
    head(s, X0, 1.05, "Mission Planner")
    items(s, X0, 1.45, 5.9, 2.2, [
        "PLAN(비행 계획) → 'Load WP File' 로 .waypoints 열기",
        "TAKEOFF 고도, DO_CHANGE_SPEED 속도, 경로점(Relative), 마지막 RTL/LAND 확인",
        "'Write WPs' 로 쓰고 'Read WPs' 로 다시 읽어 확인",
    ], size=14, gap=6)
    head(s, 6.85, 1.05, "QGroundControl")
    items(s, 6.85, 1.45, 5.9, 2.2, [
        "Plan 화면에서 .waypoints 를 열어 올림",
        "_fence.plan 을 열어 GeoFence 를 올림 (미션은 들어 있지 않음)",
    ], size=14, gap=6)
    head(s, X0, 3.65, "비행 제어기 설정 (권장)", w=12)
    table(s, X0, 4.05, 12.15, [
        ["매개변수", "권장", "이유"],
        ["FENCE_ENABLE", "1", "11/27 로그는 0 (지오펜스 꺼짐)"],
        ["FENCE_TYPE", "다각형(4) 포함", "금지구역·비행 가능 구역 다각형 사용"],
        ["FENCE_ACTION", "현장과 협의 (예: 4 Brake)", "RTL 은 금지구역을 가로질러 돌아올 수 있음"],
        ["BATT_LOW_MAH, BATT_CRT_MAH", "0 이 아닌 값", "11/27 로그는 둘 다 0 (저전압 보호 없음)"],
    ], [3.6, 3.2, 5.35], row_h=0.42, head_size=12.5, body_size=12)
    source(s, "이 프로그램이 만든 미션과 .plan 지오펜스는 아직 실비행·지상국 불러오기로 확인하지 못함. 다음 시험에서 먼저 확인 비행 요청")

    # ── 5. ⑤ 비행 ──
    tag = "5. ⑤ 비행"
    s = D.content("5-1. ⑤ 비행 — 무엇을 하나")
    section_tag(s, tag)
    flow = [("연결", "COM · UDP ·\nSITL · 모의 · 로그"), ("점검", "GPS·출발점·\n배터리·매개변수"), ("탑재·대조", "올리고 다시 받아\n한 항목씩 비교"),
            ("비행", "시동·AUTO 는\n조종사"), ("실시간 분석", "이격·이탈·소모\n경보·소리"), ("보고서", "착지 후 자동\n계획 대비 판정")]
    bw, gap = 1.8, 0.27
    for i, (t, sub) in enumerate(flow):
        x = X0 + i * (bw + gap)
        b = box(s, x, 1.3, bw, 1.7, fill=NAVY if i == 3 else BOX, shadow=False)
        col = WHITE if i == 3 else INK
        box_text(b, [[(t, {"size": 16, "color": col})]] + [[(ln, {"size": 11.5, "bold": False, "color": col})] for ln in sub.split("\n")],
                 align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        if i < len(flow) - 1:
            arrow(s, x + bw + 0.04, 2.0, gap - 0.08, 0.3)
    head(s, X0, 3.4, "안전 원칙", w=12)
    items(s, X0, 3.8, 12.15, 3.0, [
        "이 화면은 기체를 조종하지 않음. 시동·이륙·AUTO 전환·비상 조치는 조종사가 조종기로 함",
        "매개변수는 읽기만 함. 미션·지오펜스는 운용자가 버튼을 누르고 확인할 때만, 시동이 꺼져 있을 때만 올림",
        "경보는 판단을 돕는 정보. 경보가 나면 조종사에게 알리고 조치는 조종사가 정함",
        ("확인 범위: ", "모의 기체·F09 로그 재생까지. 실기체·SITL 은 아직 — 첫 현장은 프로펠러 없이 지상에서 연결·대조부터"),
    ], size=14, gap=8)

    s = D.content("5-2. 연결")
    shot(s, "G13_connect", [
        ("텔레메트리 무선 (COM): ", "모뎀을 이 PC 에 꽂음. 속도 57600"),
        ("지상국이 넘겨주는 UDP: ", "Mission Planner 가 모뎀을 쓰면서 MAVLink 를 127.0.0.1:14550 으로 넘김 → udpin:0.0.0.0:14550"),
        ("SITL · TCP: ", "tcp:127.0.0.1:5760"),
        ("모의 기체: ", "기체 없이 리허설, 고장 주입 (옆바람·소모 +20 %·RTK 끊김)"),
        ("로그 재생: ", "FC 로그(.BIN) 다시 분석"),
        "연결 전 ④ 의 계획이 최신이어야 함",
    ], tag)

    s = D.content("5-3. 비행 전 점검")
    section_tag(s, tag)
    picture(s, img("G14_checks", width=860), X0, 1.05, w=3.2, h=5.75)
    table(s, 4.1, 1.05, 8.65, [
        ["항목", "정상", "주의 / 불가"],
        ["GPS", "RTK Fixed", "주의 3D·Float / 불가 3D 미만"],
        ["출발점", "계획과 2 m 안", "주의 2–5 m / 불가 5 m 넘음"],
        ["배터리", "상한 소모 + 예비 이상", "주의 계획 입력과 10 % 차이 / 불가 부족"],
        ["FENCE_*", "켜짐 · 다각형 · RTL 아님", "주의: 꺼짐 또는 RTL"],
        ["BATT_LOW·CRT_MAH", "0 이 아님", "주의: 저용량 보호 없음"],
        ["경로점 반경", "짧은 구간의 절반 이하", "주의: 일찍 지나칠 수 있음"],
    ], [2.2, 2.6, 3.85], row_h=0.5, head_size=12.5, body_size=12)
    items(s, 4.1, 4.85, 8.65, 1.9, [
        "연결하면 자동으로 돌고, '점검 실행' 으로 다시 돌림",
        "불가가 하나라도 있으면 비행하지 않음. 주의는 현장 책임자가 판단",
        "그림은 11/27 로그와 같은 안전 설정(지오펜스·저용량 보호 꺼짐)을 넣은 모의 기체",
    ], size=13.5, gap=6)

    s = D.content("5-4. 미션 탑재와 대조")
    section_tag(s, tag)
    picture(s, img("G15_upload", width=860), X0, 1.05, w=3.2, h=5.75)
    items(s, 4.1, 1.1, 8.65, 5.6, [
        ("미션 올리기 + 대조: ", "확인 창 → 올림 → 기체에서 다시 내려받아 명령·좌표·고도·속도를 한 항목씩 비교"),
        "시동이 걸려 있으면 올리지 않음",
        ("지오펜스도: ", "금지구역(+여유)·활주로 다각형도 올리고 대조. 동작은 FENCE_ENABLE=1 일 때만 (지상국에서 설정)"),
        ("대조만: ", "지상국에서 .waypoints 를 올렸을 때 기체 안 미션이 계획과 같은지만 확인"),
        ("모의 기체 이륙: ", "리허설에서만 시동·AUTO 를 대신하는 버튼 (실기체에는 없음)"),
    ], size=15, gap=10)

    s = D.content("5-5. 실시간 분석")
    shot(s, "G16_live", [
        ("배너: ", "단계 · 시동 후 시간 · 모드 · GPS · 전압·전류. 경보면 빨갛게 깜박이고 소리"),
        ("숫자: ", "고도, 경로 이탈, 진행 %, 가장 가까운 금지구역 이격(기체 끝), 소모/예측, 예상 착륙 잔량"),
        ("그래프 위: ", "소모 mAh — 주황 실측, 파랑 점선 예측, 회색 상한"),
        ("그래프 아래: ", "금지구역까지 기체 끝 거리, 빨간 선 = 여유거리"),
        ("지도: ", "주황 원 기체, 주황 선 실제 궤적"),
    ], tag)

    s = D.content("5-6. 실시간 지표와 경보 기준")
    section_tag(s, tag)
    table(s, X0, 1.1, 12.15, [
        ["지표", "계산", "주의 (주황)", "경보 (빨강)"],
        ["금지구역 이격", "기체 위치 → 구역 경계 − 기체 반경 0.52 m (프로펠러 끝)", "< 여유 + 0.5 m", "< 여유 (1 m)"],
        ["경로 이탈", "미션 경로에서 옆으로 벗어난 거리 (경로 비행 중)", "> 0.5 m", "> 1.0 m"],
        ["소모 / 예측", "FC 누적 mAh 대 같은 진행 위치의 예측 (이륙 25 s 뒤부터)", "> +8 %", ""],
        ["예상 착륙 잔량", "남은 예측 소모 × max(실측/예측, 1) 로 끝까지 연장", "", "< 예비 %"],
        ["GPS", "GPS_RAW_INT fix", "RTK Fixed 아님", "3D 미만"],
        ["통신", "마지막 위치 수신 뒤 시간", "", "> 2.5 s"],
        ["고도", "이륙점 기준", "계획과 1.5 m 차이", ""],
    ], [2.0, 6.15, 2.0, 2.0], row_h=0.55, head_size=12.5, body_size=12.5, first_col_center=True)
    source(s, "시간은 기체 시계(time_boot_ms) 기준 — 무선 지연·배속 리허설에 흔들리지 않음. 경보 발생·해제 시각은 기록 창과 events.jsonl 에 남음")

    s = D.content("5-7. 비행 후 보고서")
    section_tag(s, tag)
    picture(s, img("G17_report", width=860), X0, 1.05, w=3.2, h=5.75)
    items(s, 4.1, 1.1, 8.65, 1.6, [
        "착지·시동 꺼짐에서 자동으로 뜸: 비행 시간·소모·착륙 잔량·구역별 최소 이격·경로 이탈·GPS·경보 수를 계획과 비교",
        ("모델 보정 비율: ", "실측 소모 / 예측. 여러 비행에서 치우치면 X650 배터리 모델 재보정"),
    ], size=13.5, gap=6)
    table(s, 4.1, 3.05, 8.65, [
        ["파일 (flights\\날짜_시각_방식\\)", "내용"],
        ["report.json", "판정표 · 결론 · 보정 비율 · 사건 · 시계열"],
        ["telemetry.csv", "0.2 s 마다 위치·소모·모드·GPS·이탈·이격·예측"],
        ["events.jsonl", "시동·이륙·모드 변경·경보 발생/해제·착지"],
        ["request.json · mission.waypoints", "이 비행의 계획 입력과 올린 미션 (재현용)"],
    ], [3.4, 5.25], row_h=0.5, head_size=12.5, body_size=12, first_col_center=False)

    s = D.content("5-8. 지난 비행 다시 보기 — 11/27 F09 로그 재생")
    section_tag(s, tag)
    picture(s, img("G18_replay_alarm"), X0, 1.05, w=8.3, h=8.3 * 1640 / 2800)
    picture(s, img("G19_replay_report", width=860), 9.2, 1.05, w=3.2, h=5.75)
    items(s, X0, 6.0, 8.3, 0.9, [
        "업체 파일럿 경로는 여유 1 m 선 위에 경로점 → 15.9 s 에 구역 A 경보, 최소 이격 기체 끝 0.25 m (중심 0.77 m)",
    ], size=13)

    # ── 6. 점검·문제 해결 ──
    s = D.content("6-1. 비행 전 점검표")
    section_tag(s, "6. 점검표와 문제 해결")
    table(s, X0, 1.15, 12.15, [
        ["번호", "확인할 것", "확인"],
        ["1", "금지구역·활주로 좌표가 오늘 측량(또는 확정)한 값인가", "□"],
        ["2", "출발점이 실제 이륙 위치(홈)와 같은가", "□"],
        ["3", "배터리 잔량을 실제 값으로 넣었는가", "□"],
        ["4", "판정이 '비행 가능'(초록)이고 금지구역 거리가 모두 ✔ 인가", "□"],
        ["5", "'주의' 항목을 읽고 조치했는가 (실측 범위 밖 속도·고도·바람)", "□"],
        ["6", "지상국에 올린 미션을 다시 읽어 경로점·고도·속도를 확인했는가", "□"],
        ["7", "지오펜스·배터리 보호 매개변수가 켜져 있는가", "□"],
        ["8", "⑤ 비행 전 점검에 '불가'(빨강)가 없는가", "□"],
        ["9", "⑤ '미션 대조' 가 정상(기체 미션 = 계획)인가", "□"],
        ["10", "조종사와 경보 전달 방법과 조치(BRAKE·LOITER·RTL)를 정했는가", "□"],
    ], [0.9, 10.15, 1.1], row_h=0.5, head_size=13, body_size=13.5,
        aligns=[PP_ALIGN.CENTER, PP_ALIGN.LEFT, PP_ALIGN.CENTER])

    s = D.content("6-2. 자주 나오는 메시지와 조치")
    section_tag(s, "6. 점검표와 문제 해결")
    table(s, X0, 1.1, 12.15, [
        ["메시지", "원인", "조치"],
        ["목적지가 금지구역 여유 안 또는 비행 가능 구역 밖", "목적지가 (여유 + 1.02 m) 안", "'이 지점으로 옮기기' 또는 자동 옮김"],
        ["출발점이 금지구역 여유 안 또는 비행 가능 구역 밖", "출발점이 너무 가까움", "출발점을 옮김"],
        ["금지구역 여유를 지키는 경로가 없습니다", "통로가 좁음", "여유거리·구역 모양·활주로 확인"],
        ["비행 가능 구역이 … 보다 좁습니다", "비행 가능 구역이 너무 작음", "구역 좌표 확인"],
        ["출발점에서 … m 떨어진 좌표가 있습니다", "2 km 밖 (위도·경도 순서 바뀜 등)", "좌표 순서·값 확인"],
        ["서버에 연결할 수 없습니다", "명령 창이 닫힘", "실행 파일 다시 실행"],
        ["비행 불가 (빨강)", "상한 소모 후 잔량 < 예비", "배터리 교체, 속도·경로 조정"],
        ["기체 응답 없음 (⑤ 연결)", "포트·속도 틀림, 다른 프로그램이 COM 사용", "57600 확인, 지상국과 같이 쓰면 UDP"],
        ["미션 대조: … 다름", "기체 미션이 계획과 다름", "다시 '미션 올리기 + 대조'"],
    ], [5.2, 3.6, 3.35], row_h=0.5, head_size=12.5, body_size=12, first_col_center=False)

    s = D.content("6-3. MAaaS 플랫폼에서 호출하기")
    section_tag(s, "6. 점검표와 문제 해결")
    items(s, X0, 1.05, 12.15, 0.5, ["화면과 같은 계산을 HTTP 로 호출. 화면의 '요청 저장' 파일이 곧 요청 JSON"], size=14)
    table(s, X0, 1.6, 12.15, [
        ["주소", "내용"],
        ["POST /api/field/plan", "요청 JSON → 결과 JSON (waypoints, fence_plan, battery, decision, clearance, table, warnings). 오류는 400"],
        ["GET /api/field/example", "예시 요청 (고성 11/27 배치)"],
        ["GET /api/field/health", "서버 상태"],
        ["dpo-field plan 요청.json --out 폴더", "명령줄 실행. 종료 코드 0 가능, 1 배터리 불가, 2 입력 오류"],
        ["GET/POST /api/field/ops/…", "⑤ 비행: state · plan · connect · check · upload · verify · disconnect · log"],
        ["dpo-field fly | replay", "화면 없이 연결 → 점검 → 올리기 → 실시간 → 보고서 / 지난 로그 다시 분석"],
    ], [4.0, 8.15], row_h=0.44, head_size=12.5, body_size=12, first_col_center=False)
    code(s, X0, 4.95, 12.15, [
        '{"start": [35.0204137, 128.3891060], "goal": [35.0207114, 128.3890769],',
        ' "no_fly": [{"name": "A", "margin_m": 1.0, "polygon": [[위도, 경도], ...]}],',
        ' "flyable_area": [[위도, 경도], ...], "max_speed_ms": 3, "altitude_m": 3, "round_trip": true,',
        ' "battery": {"remaining_pct": 95, "capacity_mah": 10000}, "reserve_pct": 20, "snap_goal": true}',
    ], size=12)
    source(s, "선택 키: wind {speed_ms, from_deg, gust_ms}, vehicle {radius_m, tracking_error_m}, hex_hybrid, default_margin_m")

    normalize_partnames(D.prs)
    D.prs.save(out)
    print("saved", out)


if __name__ == "__main__":
    tpl = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "docs" / "drone_soc_business_talk.pptx")
    out = sys.argv[2] if len(sys.argv) > 2 else str(ROOT.parent / "현장경로계획_사용가이드_20261206.pptx")
    build(tpl, out)
