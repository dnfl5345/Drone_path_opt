"""실증 비행 기록표(xlsx) – 설계서(docs/drone_soc_flight_test_plan.hwpx)의 D1. 비행마다 한 줄, 시험 A·B 공통.

    python scripts/build_flight_test_sheet.py [--out docs/drone_soc_flight_test_sheet.xlsx]

열 이름(1행 영문 key)은 scripts/analyze_paired_flights.py 가 읽는다. 2행은 업체가 보는 한국어 설명.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[1]

# (key, 한국어 설명, 폭, 예시)
COLS = [
    ("date", "날짜 (YYYY-MM-DD)", 12, "2026-12-15"),
    ("flight_no", "비행 번호 (그날 순서)", 8, 1),
    ("test", "시험 (A=전력 모델, B=짝 비교)", 8, "B"),
    ("pair", "짝 번호 (시험 B)", 7, 1),
    ("method", "방식 (A=기존, C=제안)", 8, "A"),
    ("leg", "구간 (out=가는 편, back=오는 편, all=한 비행 전체)", 9, "out"),
    ("t_takeoff", "이륙 시각 (HH:MM:SS)", 10, "14:40:05"),
    ("t_land", "착륙 시각 (HH:MM:SS)", 10, "14:43:31"),
    ("battery_id", "배터리 번호", 8, "B1"),
    ("battery_cycles", "배터리 사이클 수 (앱)", 9, 35),
    ("mass_g", "이륙 중량 [g] (배터리·탑재 포함, 저울)", 10, 1425),
    ("payload_g", "탑재 [g]", 8, 200),
    ("soc_start", "출발 SoC [%]", 8, 98),
    ("soc_end", "종료 SoC [%]", 8, 90),
    ("plan_soc_end", "(C) 계획 화면의 도착 SoC [%]", 10, ""),
    ("forecast", "계획에 쓴 예보 (예: 2026-12-15 00Z)", 14, "2026-12-15 00Z"),
    ("s_lat", "출발 S 위도", 10, 37.12345),
    ("s_lon", "출발 S 경도", 10, 128.12345),
    ("d_lat", "도착 D 위도", 10, 37.13345),
    ("d_lon", "도착 D 경도", 10, 128.13345),
    ("alt_m", "(A) 비행 고도 [m, 지면 위]", 9, 60),
    ("speed_ms", "(A) 속도 [m/s]", 8, 10),
    ("wind_ground_ms", "지상 평균 풍속 [m/s]", 9, 3.2),
    ("wind_ground_dir", "지상 풍향 [° 불어오는 쪽]", 9, 270),
    ("gust_ms", "돌풍 [m/s]", 8, 5.1),
    ("temp_c", "기온 [°C]", 7, 8),
    ("wind_drone_ms", "기체 표시 풍속 [m/s] (있으면)", 9, ""),
    ("log_file", "비행 기록 파일 이름", 22, "DJIFlightRecord_2026-12-15_[14-40-05].txt"),
    ("kmz_file", "경로 파일 이름", 22, ""),
    ("energy_wh", "실제 소모 에너지 [Wh] (KETI 가 로그로 채움)", 10, ""),
    ("note", "특이 사항 (수동 개입, 돌풍, 중단 등)", 30, ""),
]


def build(out: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "비행"
    hdr = PatternFill("solid", fgColor="DDE7F0")
    ex = PatternFill("solid", fgColor="F3F3F3")
    ketifill = PatternFill("solid", fgColor="FFF4E5")
    thin = Side(style="thin", color="B7C3CE")
    for j, (key, ko, width, sample) in enumerate(COLS, start=1):
        c1 = ws.cell(row=1, column=j, value=key)
        c2 = ws.cell(row=2, column=j, value=ko)
        c3 = ws.cell(row=3, column=j, value=sample if sample != "" else None)
        for c in (c1, c2):
            c.fill = hdr
            c.font = Font(bold=True, size=9)
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
            c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        c3.fill = ketifill if key == "energy_wh" else ex
        c3.font = Font(italic=True, color="7F7F7F", size=9)
        ws.column_dimensions[get_column_letter(j)].width = width
    ws.row_dimensions[2].height = 48
    ws.cell(row=3, column=len(COLS) + 1, value="← 3행은 예시 (지우고 4행부터 적어도 됨)").font = Font(italic=True, color="C00000", size=9)
    ws.freeze_panes = "A4"
    for key, allowed in (("test", '"A,B"'), ("method", '"A,C"'), ("leg", '"out,back,all"')):
        col = get_column_letter([k for k, *_ in COLS].index(key) + 1)
        dv = DataValidation(type="list", formula1=allowed, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}4:{col}500")

    g = wb.create_sheet("안내")
    lines = [
        "실증 비행 기록표 – 비행(미션)마다 '비행' 시트에 한 줄씩 적습니다.",
        "",
        "• 시험 B 의 왕복은 가는 편(out)·오는 편(back) 을 각각 한 줄로 적습니다 (D 에서 착륙하므로 미션이 둘).",
        "• 시험 A (전력 모델) 는 한 비행을 한 줄로 적고 구간은 all 로 둡니다.",
        "• 짝 번호(pair)는 같은 짝의 (A)·(C) 에 같은 숫자를 적습니다. 짝마다 순서를 바꿉니다 (1쌍 A→C, 2쌍 C→A …).",
        "• 이륙 중량은 비행 묶음마다 저울로 재고, 사진을 함께 보내 주십시오.",
        "• energy_wh(주황) 칸은 비워 두십시오. 비행 기록 파일에서 한국전자기술연구원이 계산합니다.",
        "• 수동으로 개입했거나 중단한 비행도 지우지 말고 note 에 이유를 적어 주십시오 (분석에서 따로 다룸).",
        "",
        "보낼 것: 이 파일, DJI 비행 기록 원본(모든 비행), 쓴 경로 파일(.kmz), 계획 결과 화면 캡처, 중량·탑재 사진.",
    ]
    for i, t in enumerate(lines, start=1):
        g.cell(row=i, column=1, value=t).font = Font(size=10, bold=(i == 1))
    g.column_dimensions["A"].width = 110
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print("저장:", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "drone_soc_flight_test_sheet.xlsx"))
    build(Path(ap.parse_args().out))
