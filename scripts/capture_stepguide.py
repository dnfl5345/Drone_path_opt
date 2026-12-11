"""'따라하기' 가이드용 화면 캡처: 프로그램을 켜고 기능을 하나씩 눌러 가며 찍고, 눌러야 할 곳에 주황 번호를 붙인다.

Edge(또는 Chrome) 헤드리스를 DevTools 프로토콜로 움직인다 (capture_field_guide.py 의 CDP 사용).
위성 사진·현장 기상은 인터넷이 있어야 나온다.

    python scripts/capture_stepguide.py        → results/figures/stepguide/T01_*.png …
"""
from __future__ import annotations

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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_field_guide import BROWSERS, CDP, H, ROOT, SCALE, W  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from dpo import field as F  # noqa: E402

OUT = ROOT / "results" / "figures" / "stepguide"
PANEL = (W - 430, 40, 430, H - 40)
ORANGE = (228, 108, 10)


def wait(s):
    return f"await new Promise(r => setTimeout(r, {int(s * 1000)}));"


def shot(c, name, marks=(), clip=None, pre=""):
    """pre(JS) 실행 → 캡처 → marks [(CSS 선택자, 번호)] 자리에 주황 테두리와 번호."""
    from PIL import Image, ImageDraw, ImageFont
    if pre:
        c.js(pre)
    rects = c.js("return " + json.dumps([m[0] for m in marks]) + """.map(s => { const e = document.querySelector(s); if (!e) return null;
        const r = e.getBoundingClientRect(); return r.width && r.height ? [r.left, r.top, r.width, r.height] : null; });""") if marks else []
    data = dict(format="png", captureBeyondViewport=False)
    if clip:
        data["clip"] = dict(x=clip[0], y=clip[1], width=clip[2], height=clip[3], scale=1)
    import base64
    p = OUT / f"{name}.png"
    p.write_bytes(base64.b64decode(c.call("Page.captureScreenshot", **data)["data"]))
    if marks:
        im = Image.open(p).convert("RGB")
        d = ImageDraw.Draw(im)
        font = ImageFont.truetype(r"C:\Windows\Fonts\malgunbd.ttf", 30)
        ox, oy = (clip[0], clip[1]) if clip else (0, 0)
        for (sel, num), r in zip(marks, rects):
            if r is None:
                print("     (없음:", sel, ")")
                continue
            x, y, w, h = ((r[0] - ox) * SCALE, (r[1] - oy) * SCALE, r[2] * SCALE, r[3] * SCALE)
            pad = 5
            d.rounded_rectangle([x - pad, y - pad, x + w + pad, y + h + pad], radius=8, outline=ORANGE, width=5)
            cx, cy = max(22, x - pad - 4), max(22, y - pad - 4)
            d.ellipse([cx - 20, cy - 20, cx + 20, cy + 20], fill=ORANGE, outline=(255, 255, 255), width=3)
            d.text((cx, cy - 1), str(num), fill=(255, 255, 255), font=font, anchor="mm")
        im.save(p)
    print("  ", name)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    srv = {}
    from http.server import ThreadingHTTPServer
    orig = ThreadingHTTPServer.serve_forever

    def cap(self, *a, **k):
        srv["s"] = self
        return orig(self, *a, **k)

    ThreadingHTTPServer.serve_forever = cap
    flights = tempfile.mkdtemp(prefix="stepcap_flights_")
    threading.Thread(target=F.serve, kwargs=dict(port=0, flights_dir=flights), daemon=True).start()
    while "s" not in srv:
        time.sleep(0.05)
    url = f"http://127.0.0.1:{srv['s'].server_address[1]}/"
    exe = next(b for b in BROWSERS if os.path.exists(b))
    prof = tempfile.mkdtemp(prefix="stepcap_")
    port = 9334
    br = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={prof}",
                           f"--window-size={W},{H}", "--hide-scrollbars", "--lang=ko-KR", "--disable-extensions", "--no-first-run",
                           "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
                           "--disable-features=msUndersideButton,msHubApps,msEdgeSidebarV2,msCopilotButton,EdgeCollections", "about:blank"],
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
        time.sleep(3.5)
        tiles = wait(2.5)
        c.js("window.confirm = () => true; window.alert = (m) => { window._alert = m; };")

        # ---- 0. 처음 화면
        shot(c, "T01_start", [("#bExample", 1), ("nav.tabs", 2), ("#bPlan", 3), ("#mapbar", 4), ("#vChip", 5)])
        # ---- 1. 구역
        shot(c, "T02_example", [("#bExample", 1), ("#bFit", 2)], pre="document.getElementById('bExample').click();" + wait(0.8) + tiles)
        shot(c, "T03_drawzone", [("#bDrawZone", 1), ("#modebar", 2)], pre="""
          document.getElementById('bDrawZone').click();
          const b = map.getBounds(), s = b.getSouth(), n = b.getNorth(), w = b.getWest(), e = b.getEast();
          [[0.40, 0.56], [0.41, 0.62], [0.33, 0.625]].forEach(p => map.fire('click', { latlng: L.latLng(s + (n - s) * p[0], w + (e - w) * p[1]) }));""" + wait(0.3))
        c.js("""const b = map.getBounds(), s = b.getSouth(), n = b.getNorth(), w = b.getWest(), e = b.getEast();
          map.fire('click', { latlng: L.latLng(s + (n - s) * 0.325, w + (e - w) * 0.565) });
          document.getElementById('bModeDone').click();""" + wait(0.3))
        row = "#zoneTable tbody tr:nth-child(3) "
        shot(c, "T04_zonetable", [(row + "td:nth-child(1) input", 1), (row + "td:nth-child(2) input", 2), (row + "td:nth-child(3) input", 3),
                                  (row + "[data-a=sel]", 4), (row + "[data-a=del]", 5), ("#dMargin", 6)],
             pre="S.zones[0].height_m = 2; S.zones[1].height_m = 5; changed();" + wait(0.3))
        shot(c, "T05_paste", [("#txtPoly", 1), ("#bPasteZone", 2), ("#bPasteFly", 3)], clip=PANEL, pre="""S.zones.pop(); S.sel = -1; changed();
          document.getElementById('txtPoly').value = '35.02040110, 128.38916750\\n35.02040800, 128.38922300\\n35.02045600, 128.38921500\\n35.02044900, 128.38915900';
          document.getElementById('txtPoly').scrollIntoView();""" + wait(0.3))
        shot(c, "T06_flyarea", [("#bDrawFly", 1), ("#bDelFly", 2), ("#flyInfo", 3)], clip=PANEL,
             pre="document.getElementById('txtPoly').value = ''; document.querySelector('#t1').scrollTop = 0;" + wait(0.2))
        # ---- 2. 출발·목적지
        shot(c, "T07_points", [("#bPickStart", 1), ("#sLat", 2), ("#bPickGoal", 3), ("#snap", 4)],
             pre="document.querySelector('[data-tab=t2]').click();" + wait(0.3))
        # ---- 3. 비행 조건
        shot(c, "T08_cond", [("#speed", 1), ("#alt", 2), ("#trip", 3), ("#batPct", 4), ("#reserve", 5)], clip=PANEL,
             pre="document.querySelector('[data-tab=t3]').click(); document.getElementById('speed').value = 3;"
                 "document.getElementById('speed').dispatchEvent(new Event('change'));" + wait(0.3))
        shot(c, "T09_wind", [("#windSrc", 1), ("#bWx", 2), ("#wxInfo", 3), ("#wu", 4), ("#conf", 5)], clip=PANEL,
             pre="const w = document.getElementById('windSrc'); w.value = 'auto'; w.dispatchEvent(new Event('change'));"
                 "await fetchWind(true); document.getElementById('batHint').scrollIntoView();" + wait(0.4))
        shot(c, "T10_adv", [("#trk", 1), ("#vMargin", 2), ("#maxAlt", 3), ("#climbOver", 4)], clip=PANEL,
             pre="const p = document.getElementById('t3'); p.scrollTop = p.scrollHeight;" + wait(0.3))
        # ---- 4. 경로 계획 → 결과
        shot(c, "T11_result", [("#bPlan", 1), ("#verdict", 2), (".stats", 3), ("#confBox", 4)], pre="await runPlan(); fitAll();" + tiles)
        shot(c, "T12_alt", [("#clrTable", 1), ("#alt3d", 2), ("#warnBox", 3)], clip=PANEL,
             pre="document.getElementById('clrTable').scrollIntoView(); document.getElementById('t4').scrollTop -= 40;" + wait(0.3))
        shot(c, "T13_3d", [("#b3d", 1), ("#v3legend", 2)], pre="window.View3D.open();" + wait(6))
        c.js("window.View3D.close();")
        shot(c, "T14_files", [("#stem", 1), ("#dWp", 2), ("#dFence", 3), ("#dCsv", 4), ("#dJson", 5)], clip=PANEL,
             pre="const p = document.getElementById('t4'); p.scrollTop = p.scrollHeight;" + wait(0.3))
        shot(c, "T15_save", [("#bSave", 1), ("#bOpen", 2), ("#bReset", 3)], clip=(W - 700, 0, 700, 44))
        # ---- 5. 비행
        shot(c, "T16_connect", [("#oKind", 1), ("#oSpeed", 2), ("#oFault", 3), ("#oConnect", 4)],
             pre="showTab('t5'); const k = document.getElementById('oKind'); k.value = 'sim'; k.onchange(); document.getElementById('oSpeed').value = '2';" + wait(0.4))
        c.js("document.getElementById('oConnect').click();" + wait(4)
             + "for (let i = 0; i < 20 && !document.getElementById('oChecks').innerText; i++) " + wait(0.5))
        shot(c, "T17_vehicle", [("#vChip", 1), ("#oVehGrid", 2), ("#oUseStart", 3), ("#oUseBat", 4)],
             pre="document.getElementById('oVeh').scrollIntoView();" + wait(0.4))
        shot(c, "T18_checks", [("#oCheck", 1), ("#oChecks", 2), ("#oBat", 3)], clip=PANEL,
             pre="document.getElementById('oPre').scrollIntoView();" + wait(0.3))
        shot(c, "T19_upload", [("#oUpload", 1), ("#oFence", 2), ("#oUploads", 3), ("#oVerify", 4), ("#oSimGo", 5)], clip=PANEL,
             pre="document.getElementById('oFence').checked = true; document.getElementById('oUpload').click();" + wait(3)
                 + "document.getElementById('oUploads').scrollIntoView(); document.getElementById('t5').scrollTop -= 90;" + wait(0.3))
        shot(c, "T20_live", [("#opBanner", 1), ("#sClr", 2), ("#sEnd", 3), ("#cMah", 4), ("#opLog", 5)],
             pre="document.getElementById('oSimGo').click();" + wait(13) + "document.getElementById('oLiveH').scrollIntoView();" + wait(0.6))
        shot(c, "T21_live3d", [("#b3d", 1)], pre="window.View3D.open();" + wait(4))
        c.js("window.View3D.close();")
        c.js("for (let i = 0; i < 90 && document.getElementById('oRep').style.display === 'none'; i++) " + wait(1)
             + "document.getElementById('oRep').scrollIntoView();" + wait(0.5))
        c.js("document.getElementById('oDir').textContent = '비행 기록 폴더: flights\\\\20261211_150512_sim';")
        shot(c, "T22_report", [("#oVerdict", 1), ("#oRepTable", 2), ("#oDlRep", 3), ("#oDir", 4)], clip=PANEL)
        # ---- 덜 충전된 배터리 → 기체 값으로 다시 계획
        c.js("document.getElementById('oDisconnect').click();" + wait(1.5)
             + "document.getElementById('oFault').value = 'pack'; document.getElementById('oConnect').click();" + wait(5)
             + "for (let i = 0; i < 20 && !document.getElementById('oBat').innerText; i++) " + wait(0.5))
        shot(c, "T23_battery", [("#oBat", 1), ("#oBatPlan", 2)], clip=PANEL, pre="document.getElementById('oPre').scrollIntoView();" + wait(0.3))
        c.js("document.getElementById('oDisconnect').click();" + wait(1.0))
        # ---- 내 위치 표시 (위치는 캡처용 가상 값)
        shot(c, "T24_me", [("#bMe", 1)], pre="""showTab('t2');
          navigator.geolocation.watchPosition = (ok) => { ok({ coords: { latitude: S.start[0] - 0.00006, longitude: S.start[1] + 0.00009, accuracy: 8 } }); return 1; };
          document.getElementById('bMe').click(); fitAll();""" + tiles)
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
