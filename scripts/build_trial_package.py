"""업체 시운전용 배포 패키지: 설치 없이 압축만 풀면 도는 현장 경로 계획 프로그램 (Windows 64비트).

    python scripts/build_trial_package.py [--name 현장경로계획_시운전_20261207] [--no-zip]

구성
  python/      이 PC 의 Python 3.12 에서 필요한 것만 복사한 실행 환경 (numpy, shapely, pymavlink, pyserial)
  app/         dpo 중 현장 모드만 (field, field_ops, hexgrid, 화면 파일) + 자가점검
  예제/        요청 예시 JSON, 11/27 F09 비행 로그, API 호출 예
  설명서/      시운전 안내서·사용 가이드 (HWPX)
  1_현장경로계획_실행.bat, 2_자가점검.bat, 3_명령창.bat
python/python312._pth 가 경로를 고정하므로 그 PC 에 설치된 다른 Python·환경변수의 영향을 받지 않는다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOP = ROOT.parent
PY = Path(sys.base_prefix)

SITE_PKGS = ["numpy", "numpy.libs", "shapely", "shapely.libs", "pymavlink", "serial", "fastcrc", "lxml"]
LIB_SKIP = {"site-packages", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "__pycache__", "venv", "pydoc_data"}
DLL_SKIP = ("_tkinter", "tcl", "tk")
APP_FILES = ["__init__.py", "field.py", "field_ops.py", "hexgrid.py"]
STATIC = ["field.html", "field.js", "field_ops.js", "field3d.js"]
VENDOR = ["leaflet.css", "leaflet.js", "LEAFLET_LICENSE.txt", "marker-icon.png", "marker-icon-2x.png", "marker-shadow.png",
          "three.module.min.js", "OrbitControls.js", "THREE_LICENSE.txt"]

BAT_RUN = r"""@echo off
rem 현장 경로 계획 화면. 이 창을 닫으면 프로그램이 끝납니다.
chcp 65001 > nul
cd /d "%~dp0"
echo 현장 경로 계획 프로그램을 시작합니다. 브라우저가 열리지 않으면 http://127.0.0.1:8766 을 여십시오.
echo 끝내려면 이 창을 닫으십시오.
"%~dp0python\python.exe" -X utf8 -m dpo.field serve --open --flights "%~dp0비행기록" %*
if errorlevel 1 pause
"""

BAT_CHECK = r"""@echo off
rem 시운전 자가점검 (기체 연결 없음, 약 1분)
chcp 65001 > nul
cd /d "%~dp0"
"%~dp0python\python.exe" -X utf8 "%~dp0app\trial_selfcheck.py" "%~dp0."
echo.
pause
"""

BAT_CMD = r"""@echo off
rem 명령줄 사용 (dpo-field plan / fly / replay). 예:
rem   dpo-field plan 예제\요청_예시_고성1127.json --out 결과
rem   dpo-field fly 예제\요청_예시_고성1127.json --url COM5
rem   dpo-field replay 예제\F09_FC로그_00000028.BIN
chcp 65001 > nul
cd /d "%~dp0"
doskey dpo-field="%~dp0python\python.exe" -X utf8 -m dpo.field $*
echo 명령 예:  dpo-field plan 예제\요청_예시_고성1127.json --out 결과
echo           dpo-field replay 예제\F09_FC로그_00000028.BIN
echo           dpo-field --help
cmd /k
"""

API_EXAMPLE = """# MAaaS 연동: HTTP API 호출 예 (1_현장경로계획_실행.bat 을 켠 상태에서)
# 다른 PC 에서 부르려면 3_명령창.bat 에서:  "python\\python.exe" -X utf8 -m dpo.field serve --host 0.0.0.0

# 1) PowerShell
$req = Get-Content -Raw -Encoding UTF8 예제\\요청_예시_고성1127.json
$res = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8766/api/field/plan -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($req))
$res.decision            # 비행 가능 여부, 예상 소모, 착륙 잔량
$res.waypoints | Out-File -Encoding ascii mission.waypoints

# 2) curl
curl -X POST http://127.0.0.1:8766/api/field/plan -H "Content-Type: application/json" --data-binary @예제/요청_예시_고성1127.json

# 3) Python
import json, urllib.request
req = json.load(open("예제/요청_예시_고성1127.json", encoding="utf-8"))
r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8766/api/field/plan",
        data=json.dumps(req).encode(), headers={"Content-Type": "application/json"}))
res = json.loads(r.read()); print(res["decision"])

# 응답의 주요 항목: ok, decision{go, ...}, waypoints(QGC WPL 110 텍스트), fence_plan(QGC .plan), table(경로점별 좌표·도달 시각)
# 상태 확인: GET http://127.0.0.1:8766/api/field/health
"""


def copy_runtime(dst: Path):
    dst.mkdir(parents=True)
    for f in ["python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"]:
        shutil.copy2(PY / f, dst / f)
    (dst / "DLLs").mkdir()
    for f in (PY / "DLLs").iterdir():
        if f.is_file() and not f.name.lower().startswith(DLL_SKIP):
            shutil.copy2(f, dst / "DLLs" / f.name)
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    for d in (PY / "Lib").iterdir():
        if d.name in LIB_SKIP:
            continue
        if d.is_dir():
            shutil.copytree(d, dst / "Lib" / d.name, ignore=ign)
        else:
            (dst / "Lib").mkdir(exist_ok=True)
            shutil.copy2(d, dst / "Lib" / d.name)
    sp_src, sp = PY / "Lib" / "site-packages", dst / "Lib" / "site-packages"
    sp.mkdir()
    for name in SITE_PKGS:
        shutil.copytree(sp_src / name, sp / name, ignore=ign)
        for di in sp_src.glob(f"{name}-*.dist-info"):
            shutil.copytree(di, sp / di.name)
    shutil.copytree(sp_src / "pyserial-3.5.dist-info", sp / "pyserial-3.5.dist-info", dirs_exist_ok=True)
    # pymavlink 방언은 ArduPilot 용만 남김 (45 MB → 약 2 MB). 생성된 방언 .py 는 각각 자기 완결형
    keep = {"__init__.py", "all.py", "ardupilotmega.py", "common.py", "minimal.py", "standard.py"}
    for f in (sp / "pymavlink" / "dialects").glob("v*/*"):
        if f.is_file() and f.name not in keep:
            f.unlink()
    # 경로 고정 (격리 모드): 그 PC 의 PYTHONPATH·PYTHONHOME·다른 Python 설치를 무시
    (dst / "python312._pth").write_text("Lib\nDLLs\nLib\\site-packages\n..\\app\nimport site\n", encoding="ascii")


def copy_app(dst: Path):
    pkg = dst / "dpo"
    (pkg / "webapp" / "static" / "vendor").mkdir(parents=True)
    for f in APP_FILES:
        shutil.copy2(ROOT / "src" / "dpo" / f, pkg / f)
    (pkg / "webapp" / "__init__.py").write_text("", encoding="utf-8")
    st = ROOT / "src" / "dpo" / "webapp" / "static"
    for f in STATIC:
        shutil.copy2(st / f, pkg / "webapp" / "static" / f)
    for f in VENDOR:
        shutil.copy2(st / "vendor" / f, pkg / "webapp" / "static" / "vendor" / f)
    shutil.copy2(ROOT / "scripts" / "trial_selfcheck.py", dst / "trial_selfcheck.py")


def copy_examples(dst: Path):
    sys.path.insert(0, str(ROOT / "src"))
    from dpo.field import EXAMPLE
    dst.mkdir()
    (dst / "요청_예시_고성1127.json").write_text(json.dumps(EXAMPLE, ensure_ascii=False, indent=1), encoding="utf-8")
    f09 = sorted((TOP / "20261127_고성비행시험_자료" / "자동비행").glob("*F09*/*.BIN"))
    if f09:
        shutil.copy2(f09[0], dst / f"F09_{f09[0].name}")
    (dst / "API_호출_예.txt").write_text(API_EXAMPLE, encoding="utf-8")


def build(name: str, do_zip: bool) -> Path:
    out = TOP / name
    if out.exists():
        try:
            shutil.rmtree(out)
        except PermissionError:      # 폴더를 연 창이 있으면 폴더 자체는 못 지운다 – 내용만 비우고 그대로 쓴다
            for c in list(out.iterdir()):
                shutil.rmtree(c) if c.is_dir() else c.unlink()
    out.mkdir(exist_ok=True)
    copy_runtime(out / "python")
    copy_app(out / "app")
    copy_examples(out / "예제")
    man = out / "설명서"
    man.mkdir()
    for f in ["현장경로계획_시운전안내서_20261207.hwpx", "현장경로계획_사용가이드_20261206.hwpx"]:
        if (TOP / f).is_file():
            shutil.copy2(TOP / f, man / f)
        else:
            print("주의: 설명서 없음 –", f)
    for fn, txt in [("1_현장경로계획_실행.bat", BAT_RUN), ("2_자가점검.bat", BAT_CHECK), ("3_명령창.bat", BAT_CMD)]:
        (out / fn).write_bytes(txt.replace("\n", "\r\n").encode("utf-8"))
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"폴더: {out} ({size / 1e6:.0f} MB)")
    if do_zip:
        zp = out.with_suffix(".zip")
        if zp.exists():
            zp.unlink()
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for f in sorted(out.rglob("*")):
                if f.is_file():
                    z.write(f, Path(name) / f.relative_to(out))
        print(f"압축: {zp} ({zp.stat().st_size / 1e6:.1f} MB)")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="현장경로계획_시운전_20261207")
    ap.add_argument("--no-zip", action="store_true")
    a = ap.parse_args()
    build(a.name, not a.no_zip)
