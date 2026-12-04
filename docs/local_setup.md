# 로컬(내 PC) 세션에서 이 저장소로 실험 이어 가기

대용량 실험(여러 날·여러 지역 반복, 새 지역 구축)은 로컬 PC 에서 돌리고, 결과(`results/*.json`, 그림)와 코드 변경만 저장소에 올리는 것을 기준으로 정리했습니다.

## 1. 받기와 설치

```bash
git clone https://github.com/dnfl5345/Drone_path_opt.git
cd Drone_path_opt
git checkout main          # PR #1 을 합친 브랜치. 새 작업은 main 에서 새 브랜치를 만들어 한다
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev,mavlink,region]"
pytest -q                  # 74개 통과가 기준 (지형 타일이 없으면 1개는 건너뜀)
```

- Python 3.10 이상. 예보(GRIB) 읽기는 `eccodes` (Windows·macOS·Linux 설치 파일 있음).
- 보고서(HWPX) 생성 스크립트는 `pip install "python-hwpx<7"` 가 추가로 필요하다 (7.0 에서 함수 인자 이름이 바뀜).
- 매뉴얼(docx)·화면 캡처 스크립트는 Node.js 의 `docx`, `playwright` 패키지가 필요하다.

## 2. 저장소에 있는 자료와 없는 자료

| 자료 | 저장소 | 없을 때 |
|---|---|---|
| 판교·창원 지형·건물 격자 `data/processed/*.npz` | 있음 | – |
| GFS 예보 (실험에 쓴 날들) `data/raw/gfs_*.npz` | 있음 (389개) | – |
| ADS-B 항적 `data/raw/adsb/` | 있음 | – |
| 실험 결과 `results/*.json`, 그림 `results/figures/` | 있음 | – |
| Copernicus 지형 원본 `data/raw/*.tif` | **없음** (용량) | 격자를 다시 만들 때 자동으로 받음 (`scripts/build_site.py`, `dpo-site create`) |
| Overture 건물 원본 `data/raw/overture_buildings*.json` | **없음** | 같음. 3D 화면의 건물 모양에 쓰이며, 없으면 격자 상자로 그림 |
| CMU M100 비행 자료 `data/raw/cmu_m100_flight_level.csv` | **없음** | 전력 모델 보정(E0)을 처음 돌릴 때 자동으로 받음 (`dpo.energy.load_cmu`) |
| 사용자가 만든 지역 `sites/*.json` 과 그 격자·예보 | **없음** (`.gitignore`) | 그 PC 에서 `dpo-site create` 로 다시 만듦 |

새로 받는 자료는 모두 공개 자료이며 인터넷이 필요하다 (회사망이면 `copernicus-dem-30m.s3.amazonaws.com`, `overturemaps-us-west-2.s3.amazonaws.com`, `noaa-gfs-bdp-pds.s3.amazonaws.com` 를 열어야 함).

## 3. 실험 진입점

| 실험 | 명령 | 결과 |
|---|---|---|
| E13 기존 경로 대비 (다일·다경로) | `PYTHONPATH=src python scripts/exp_superiority.py run pangyo m4t` → `… analyze` | `results/E13_*.json`, `F28_superiority.png` |
| E15 실시간 엔진 폐루프 | `PYTHONPATH=src python scripts/exp_live_closed_loop.py run pangyo m4t` → `… analyze` | `results/E15_*.json` |
| E16 예보 오차·신뢰도 | `PYTHONPATH=src python scripts/exp_reliability.py model` → `run changwon x650` → `analyze` | `results/E16_*.json`, `wind_error_model.json` |
| E17 배터리 안전여유 확보율 | `PYTHONPATH=src python scripts/exp_kpi_reserve.py run pangyo` → `… analyze` | `results/E17_*.json`, `F39_kpi_reserve.png` |
| 새 지역 | `dpo-site create --name 이름 --lat 위도 --lon 경도 --size 4` | 저장소의 `sites/`, `data/processed/site_grid_r….npz` (커밋되지 않음) |
| 배포판 인수 시험 | `python scripts/release_test.py <빈 폴더>` | `docs/manual_img/install_log.json` |
| 실증 짝 비교 분석 | `python scripts/analyze_paired_flights.py 기록표.xlsx --out results/E18_field_pairs.json` | Q1·Q2 통계 |

- 실험 스크립트는 날짜별로 프로세스 4개를 쓴다 (`ProcessPoolExecutor(4)`). 코어가 많으면 각 스크립트의 그 숫자를 올리면 빨라진다.
- E16·E17 은 36일 표본 전체에서 수십 분, E13 은 지역·기체마다 수십 분 정도 걸렸다 (클라우드 4코어 기준).
- 결과 수치를 쓰는 문서(결과보고서·사업보고서·발표자료·논문 원고)는 `scripts/report_values.py` 를 통해 `results/` 에서 수치를 읽으므로, 실험을 다시 돌린 뒤 해당 생성 스크립트를 다시 실행하면 수치가 따라 바뀐다.

## 4. 실증 비행 자료가 오면

1. 업체 회신: 기록표(`docs/drone_soc_flight_test_sheet.xlsx` 양식), DJI 비행 기록 원본, 경로 파일, 계획 화면 캡처, 중량 사진 (설계서 `docs/drone_soc_flight_test_plan.hwpx` 7장).
2. 비행 기록에서 전압·전류를 적분해 기록표의 `energy_wh` 를 채운다 (M4T 비행 기록은 해독 절차가 필요할 수 있음 – 설계서 7장 주석).
3. `analyze_paired_flights.py` 로 짝 차이 통계를 내고, 논문 원고(`docs/paper/manuscript_ko_jkspe.md`) 7.2절의 [자료필요] 를 채운다.

## 5. 저장소에 올리는 방법

- 로컬에서 `main` 으로부터 새 브랜치를 만들어 커밋하고 PR 을 연다.
- `data/raw/*.tif`, Overture 원본, `dist/` 는 `.gitignore` 로 빠진다. 새 대용량 원자료는 올리지 말고 받는 스크립트를 남긴다.
- 저장소는 공개 저장소이다. 연구책임자 이름 등 개인 정보는 생성 스크립트의 인자(예: `build_final_report_hwpx.py --pi`)로만 넣고 커밋하지 않는다.
