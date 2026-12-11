"""3차원 재생 페이지(results/viewer3d/index.html)를 머리 없는 Edge/Chrome 으로 한 프레임씩 찍어 MP4 로 만든다.

사용: python scripts/record_viewer3d.py F09 [--rate 2] [--fps 15]  → results/video/x650_1127_<비행>_3d.mp4
필요: Microsoft Edge 또는 Chrome, pip install websocket-client imageio imageio-ffmpeg, 인터넷 (지도 타일·라이브러리)
"""
import argparse
import base64
import io
import json
import os
import subprocess
import tempfile
import time
import urllib.request

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"]


class CDP:
    def __init__(self, ws_url):
        import websocket
        self.ws = websocket.create_connection(ws_url, timeout=60, suppress_origin=True)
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
        r = self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        return r.get("result", {}).get("value")


def main():
    import imageio.v2 as imageio
    from PIL import Image
    ap = argparse.ArgumentParser()
    ap.add_argument("flight", nargs="?", default="F09")
    ap.add_argument("--rate", type=float, default=2.0)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--size", default="1280,720")
    a = ap.parse_args()
    exe = next(b for b in BROWSERS if os.path.exists(b))
    page = os.path.abspath(os.path.join(ROOT, "results", "viewer3d", "index.html")).replace("\\", "/")
    url = "file:///" + urllib.request.pathname2url(page).lstrip("/") + f"#{a.flight}&rec"
    url = url.replace("file:////", "file:///")
    port = 9333
    prof = tempfile.mkdtemp(prefix="rec3d_")
    proc = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={prof}",
                             f"--window-size={a.size}", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                             "--hide-scrollbars", "--remote-allow-origins=*", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json").read())
                pg = next(t for t in tabs if t.get("type") == "page")
                break
            except Exception:
                time.sleep(0.2)
        c = CDP(pg["webSocketDebuggerUrl"])
        w, h = map(int, a.size.split(","))
        c.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
        c.call("Page.enable")
        c.call("Page.navigate", url=url)
        for _ in range(300):
            if c.js("window.__ready === true"):
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("페이지 준비 안 됨 (지도·라이브러리 로딩 실패?)")
        info = c.js(f"(() => {{ const T = S.tracks['{a.flight}']; const sm = simOf('{a.flight}'); "
                    f"return {{tmax: Math.max(T.t.at(-1), sm ? sm.timestamps.at(-1) : 0), lat: S.home[0], lon: S.home[1]}}; }})()")
        tmax = info["tmax"]
        frames = np.arange(0, tmax + 0.5, a.rate / a.fps)
        os.makedirs(os.path.join(ROOT, "results", "video"), exist_ok=True)
        out = os.path.join(ROOT, "results", "video", f"x650_1127_{a.flight}_3d.mp4")
        wr = imageio.get_writer(out, fps=a.fps, codec="libx264", quality=8, macro_block_size=16)
        for k, t in enumerate(frames):
            f = k / max(1, len(frames) - 1)
            cam = dict(center=[info["lon"] - 0.00002, info["lat"] + 0.00020], zoom=20.0 - 0.6 * f, pitch=58 + 6 * f, bearing=-40 + 55 * f)
            c.js(f"window.__camera({json.dumps(cam)}), true")
            c.js(f"window.__setTime({t:.3f})")
            c.js("new Promise(r => { const m = map; const done = () => r(true); if (m.loaded() && m.areTilesLoaded()) requestAnimationFrame(() => requestAnimationFrame(done)); else m.once('idle', () => requestAnimationFrame(done)); setTimeout(done, 4000); })")
            shot = c.call("Page.captureScreenshot", format="png")
            img = np.asarray(Image.open(io.BytesIO(base64.b64decode(shot["data"]))).convert("RGB"))
            wr.append_data(img)
            if k == len(frames) // 2:
                Image.fromarray(img).save(out.replace(".mp4", "_mid.png"))
            if k % 50 == 0:
                print(f"{k}/{len(frames)}", flush=True)
        wr.close()
        print("저장", os.path.abspath(out), f"{len(frames)} 프레임 ({len(frames) / a.fps:.0f} s)")
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
