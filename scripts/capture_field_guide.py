"""현장 운용 화면(dpo-field serve) 사용 가이드용 화면 캡처.

Edge(또는 Chrome) 헤드리스를 DevTools 프로토콜로 움직여 화면 상태를 만들고 2배 해상도 PNG 로 저장한다.
지도 배경(Esri 위성)은 인터넷이 있어야 나온다.

  python scripts/capture_field_guide.py            → results/figures/guide/G01_*.png …
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import websocket

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dpo import field as F  # noqa: E402

OUT = ROOT / "results" / "figures" / "guide"
W, H, SCALE = 1400, 820, 2
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"]


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=120, suppress_origin=True)
        self.n = 0

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps(dict(id=self.n, method=method, params=params)))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m.get("result", {})

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=f"(async () => {{ {expr} }})()", awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r.get("result", {}).get("value")

    def shot(self, name, clip=None):
        p = dict(format="png", captureBeyondViewport=False)
        if clip:
            x, y, w, h = clip
            p["clip"] = dict(x=x, y=y, width=w, height=h, scale=1)
        data = self.call("Page.captureScreenshot", **p)["data"]
        (OUT / f"{name}.png").write_bytes(base64.b64decode(data))
        print("  ", name)


LAYOUT = [("tools", "1"), ("base", "2"), ("map", "3"), ("tabs", "4"), ("verdict", "5"), ("srv", "6")]


def annotate(src, dst, rects):
    """화면 구성 그림: 영역마다 주황 테두리 + 번호."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.open(src).convert("RGB")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\malgunbd.ttf", 44)
    except OSError:
        font = ImageFont.load_default()
    for key, num in LAYOUT:
        x, y, w, h = (v * SCALE for v in rects[key])
        pad = 6
        if key == "map":
            x, y, w, h = x + 14, y + 14, w - 28, h - 28
        d.rectangle([x - pad, y - pad, x + w + pad, y + h + pad], outline=(228, 108, 10), width=7)
        cx, cy = (x + w - 34, y + 34) if key in ("map",) else (x - 30 if x > 60 else x + w + 40, y + h / 2)
        if key == "tools":
            cx, cy = x - 40, y + h / 2
        if key == "srv":
            cx, cy = x + w - 60, y + h / 2
        if key == "base":
            cx, cy = x + w + 44, y + h / 2
        if key == "tabs":
            cx, cy = x + 30, y + h / 2
        r = 27
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(228, 108, 10), outline=(255, 255, 255), width=4)
        d.text((cx, cy), num, fill=(255, 255, 255), font=font, anchor="mm")
    im.save(dst)
    print("  ", dst.stem)


PANEL = (W - 430, 40, 430, H - 40)
F09 = sorted(Path(r"D:/drone flight algorithm/20261127_고성비행시험_자료/자동비행").glob("*F09*/*.BIN"))


def flight_shots(c, url, tiles):
    """⑤ 비행: 모의 기체 리허설(정상) → 점검 → 올리기·대조 → 실시간 → 보고서, 그리고 F09 로그 재생(경보)."""
    wait = lambda s: f"await new Promise(r => setTimeout(r, {int(s * 1000)}));"  # noqa: E731
    c.js("document.getElementById('speed').value = 3; document.getElementById('speed').dispatchEvent(new Event('change'));"
         "await runPlan(); fitAll(); showTab('t5'); const k = document.getElementById('oKind'); k.value = 'sim'; k.onchange();"
         "document.getElementById('oSpeed').value = '2';" + tiles)
    c.shot("G13_connect")
    c.js("document.getElementById('oConnect').click();" + wait(4)
         + "for (let i = 0; i < 20 && !document.getElementById('oChecks').innerText; i++) " + wait(0.5))
    c.js("document.getElementById('oChecks').scrollIntoView();" + wait(0.3))
    c.shot("G14_checks", clip=PANEL)
    c.js("window.confirm = () => true; document.getElementById('oFence').checked = true; document.getElementById('oUpload').click();" + wait(3)
         + "document.getElementById('oUploads').scrollIntoView(); document.getElementById('t5').scrollTop -= 60;" + wait(0.3))
    c.shot("G15_upload", clip=PANEL)
    c.js("document.getElementById('oSimGo').click();" + wait(17) + "document.getElementById('oLiveH').scrollIntoView();" + wait(0.6))
    c.shot("G16_live")
    c.js("for (let i = 0; i < 60 && document.getElementById('oRep').style.display === 'none'; i++) " + wait(1)
         + "document.getElementById('oRep').scrollIntoView();" + wait(0.5))
    c.js("document.getElementById('oDir').textContent = '비행 기록 폴더: Drone_path_opt\\\\flights\\\\20261206_140512_sim';")
    c.shot("G17_report", clip=PANEL)
    if not F09:
        print("   (F09 로그 없음 – 재생 캡처 건너뜀)")
        return
    rq = urllib.request.Request(url + "api/field/ops/log", data=F09[0].read_bytes(), headers={"X-Filename": "F09_00000028.BIN"})
    logp = json.loads(urllib.request.urlopen(rq, timeout=60).read())["path"]
    c.js("await fetch('/api/field/ops/disconnect', {method: 'POST'}); location.reload();")
    time.sleep(2.5)
    c.js(f"""const js = await (await fetch('/api/field/ops/connect', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
            body: JSON.stringify({{kind: 'replay', log: {json.dumps(logp)}, speed: 1, request: buildRequest()}})}})).json();
          location.reload();""")
    time.sleep(2.5)
    c.js("document.getElementById('oSpeed').value = '1'; " + wait(15.2) + "document.getElementById('oLiveH').scrollIntoView();" + wait(0.6))
    c.shot("G18_replay_alarm")
    c.js("for (let i = 0; i < 60 && document.getElementById('oRep').style.display === 'none'; i++) " + wait(1)
         + "document.getElementById('oRep').scrollIntoView();" + wait(0.5))
    c.js("document.getElementById('oDir').textContent = '비행 기록 폴더: Drone_path_opt\\\\flights\\\\20261206_141020_replay';")
    c.shot("G19_replay_report", clip=PANEL)
    c.js("await fetch('/api/field/ops/disconnect', {method: 'POST'});")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    srv = {}
    from http.server import ThreadingHTTPServer
    orig = ThreadingHTTPServer.serve_forever

    def cap(self, *a, **k):
        srv["s"] = self
        return orig(self, *a, **k)

    ThreadingHTTPServer.serve_forever = cap
    flights = tempfile.mkdtemp(prefix="fieldcap_flights_")
    threading.Thread(target=F.serve, kwargs=dict(port=0, flights_dir=flights), daemon=True).start()
    while "s" not in srv:
        time.sleep(0.05)
    url = f"http://127.0.0.1:{srv['s'].server_address[1]}/"

    exe = next(b for b in BROWSERS if os.path.exists(b))
    prof = tempfile.mkdtemp(prefix="fieldcap_")
    port = 9333
    br = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={prof}",
                           f"--window-size={W},{H}", "--hide-scrollbars", "--lang=ko-KR", "--disable-extensions", "--no-first-run",
                           "--disable-features=msUndersideButton,msHubApps,msEdgeSidebarV2,msCopilotButton,EdgeCollections",
                           "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2).read())
                pg = next(t for t in tabs if t["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        c = CDP(pg["webSocketDebuggerUrl"])
        c.call("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=SCALE, mobile=False)
        c.call("Page.enable")
        c.call("Page.navigate", url=url)
        time.sleep(3)
        tiles = "await new Promise(r => setTimeout(r, 2500));"

        # G01 처음 화면
        c.shot("G01_start")
        # G02 예시 불러오기 → 구역 탭
        c.js("window.confirm = () => true; window.alert = (m) => { window._alert = m; };"
             "document.getElementById('bExample').click(); await new Promise(r => setTimeout(r, 800));" + tiles)
        c.shot("G02_zones")
        # G03 금지구역 그리기 (꼭짓점 3개 찍은 상태)
        c.js("""
          document.getElementById('bDrawZone').click();
          const b = map.getBounds(), s = b.getSouth(), n = b.getNorth(), w = b.getWest(), e = b.getEast();
          const P = (fy, fx) => L.latLng(s + (n - s) * fy, w + (e - w) * fx);
          [[0.40, 0.56], [0.41, 0.62], [0.33, 0.625]].forEach(p => map.fire('click', { latlng: P(...p) }));
          await new Promise(r => setTimeout(r, 300));""")
        c.shot("G03_draw")
        c.js("""
          const b = map.getBounds(), s = b.getSouth(), n = b.getNorth(), w = b.getWest(), e = b.getEast();
          map.fire('click', { latlng: L.latLng(s + (n - s) * 0.325, w + (e - w) * 0.565) });
          document.getElementById('bModeDone').click(); await new Promise(r => setTimeout(r, 300));""")
        c.shot("G04_zone_added")
        # G05 좌표 붙여 넣기
        c.js("""S.zones.pop(); S.sel = -1; changed();
          document.getElementById('txtPoly').value = '35.02040110, 128.38916750\\n35.02040800, 128.38922300\\n35.02045600, 128.38921500\\n35.02044900, 128.38915900';
          document.getElementById('txtPoly').scrollIntoView(); await new Promise(r => setTimeout(r, 300));""")
        c.shot("G05_paste")
        c.js("document.getElementById('txtPoly').value = ''; document.querySelector('#t1').scrollTop = 0;")
        # G06 출발·목적지 탭
        c.js("document.querySelector('[data-tab=t2]').click(); await new Promise(r => setTimeout(r, 300));")
        c.shot("G06_points")
        # G07 비행 조건 탭
        c.js("document.querySelector('[data-tab=t3]').click(); await new Promise(r => setTimeout(r, 300));")
        c.shot("G07_conditions")
        # G08 목적지 오류 (자동 옮김 끔)
        c.js("document.getElementById('snap').checked = false; changed(); await runPlan();" + tiles)
        c.shot("G08_error")
        # G09 결과 (옮기기 버튼 → 다시 계획)
        c.js("document.getElementById('bMoveGoal').click(); await new Promise(r => setTimeout(r, 1500));" + tiles)
        c.shot("G09_result")
        rects = c.js("""const q = (s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
          return { tools: q('header .tools'), base: q('#mapbar'), map: q('#mapcol'), tabs: q('nav.tabs'), verdict: q('#verdict'),
                   stats: q('.stats'), srv: q('footer') };""")
        annotate(OUT / "G09_result.png", OUT / "G00_layout.png", rects)
        # G10 결과 아래쪽 (파일 저장·경로점 표)
        c.js("const p = document.getElementById('t4'); p.scrollTop = p.scrollHeight; await new Promise(r => setTimeout(r, 300));")
        c.shot("G10_files", clip=(W - 430, 40, 430, H - 40))
        # G11 입력이 바뀜 (속도 변경)
        c.js("document.getElementById('t4').scrollTop = 0; document.getElementById('speed').value = 6;"
             "document.getElementById('speed').dispatchEvent(new Event('change')); await new Promise(r => setTimeout(r, 300));")
        c.shot("G11_stale", clip=(W - 430, 40, 430, 420))
        # G12 배경 없음 (인터넷 없을 때)
        c.js("await runPlan(); const s = document.getElementById('base'); s.value = 'none'; s.dispatchEvent(new Event('change'));"
             "await new Promise(r => setTimeout(r, 500));")
        c.shot("G12_nobase")
        c.js("const s = document.getElementById('base'); s.value = 'esri'; s.dispatchEvent(new Event('change'));")
        flight_shots(c, url, tiles)
    finally:
        br.terminate()
        try:
            br.wait(5)
        except Exception:
            br.kill()
        shutil.rmtree(prof, ignore_errors=True)
        srv["s"].shutdown()
        ThreadingHTTPServer.serve_forever = orig
        shutil.rmtree(flights, ignore_errors=True)


if __name__ == "__main__":
    main()
