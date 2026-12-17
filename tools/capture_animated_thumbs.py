#!/usr/bin/env python3
"""
Capture live WebGL/Canvas animated WebP thumbnails for Seasonal Desktop scenes on Windows.

Requirements (Windows):
  pip install playwright
  (Uses system Microsoft Edge via channel="msedge", plus ffmpeg with libwebp on PATH)

Usage:
  python tools/capture_animated_thumbs.py --packs ../seasonaldesktop/Packs
  python tools/capture_animated_thumbs.py --packs ../seasonaldesktop/Packs --only deep_ocean cabin
"""
import argparse
import functools
import http.server
import os
import socketserver
import subprocess
import threading
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

W, H = 360, 202
FPS = 12
SECONDS = 6.0
FRAMES = int(round(FPS * SECONDS))

SCENE_HTML_MAP = {
    "cabin": "Winter/Wallpaper/winter_cabin.html",
    "alpine": "Winter/Wallpaper/alpine/alpine_train.html",
    "fireside": "Winter/Wallpaper/fireside/fireside_window.html",
    "fjord": "Winter/Wallpaper/fjord/nordic_fjord.html",
    "town": "Winter/Wallpaper/winter_town.html",
    "newyear": "Winter/Wallpaper/newyear/new_year_eve.html",
    "dongbei_lunar_new_year": "Winter/Wallpaper/dongbei_cny/dongbei_new_year.html",
    "kyoto": "Spring/Wallpaper/kyoto/kyoto_sakura.html",
    "conservatory": "Spring/Wallpaper/conservatory/sunlit_conservatory.html",
    "watermill": "Spring/Wallpaper/watermill/wildflower_watermill.html",
    "wisteria": "Spring/Wallpaper/wisteria/wisteria_pond.html",
    "amalfi": "Summer/Wallpaper/amalfi/amalfi_terrace.html",
    "engawa": "Summer/Wallpaper/engawa/engawa_storm.html",
    "sunflower": "Summer/Wallpaper/sunflower/sunflower_station.html",
    "cove": "Summer/Wallpaper/cove/bioluminescent_cove.html",
    "vermont": "Autumn/Wallpaper/vermont/vermont_bridge.html",
    "study": "Autumn/Wallpaper/study/autumn_study.html",
    "arashiyama": "Autumn/Wallpaper/arashiyama/arashiyama_maple.html",
    "harvest": "Autumn/Wallpaper/harvest/harvest_lanterns.html",
}


def discover_scenes(packs_dir: Path) -> dict[str, str]:
    found = {}
    for sid, rel in SCENE_HTML_MAP.items():
        if (packs_dir / rel).is_file():
            found[sid] = rel
    remote_root = packs_dir / "Remote"
    if remote_root.is_dir():
        for d in sorted(remote_root.iterdir()):
            if not d.is_dir():
                continue
            htmls = sorted(d.glob("*.html"))
            if htmls:
                found[d.name] = str(htmls[0].relative_to(packs_dir)).replace("\\", "/")
    return found


def start_server(packs_dir: Path):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(packs_dir))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


SCENES_24H = {
    "study", "cappadocia", "valensole_lavender", "victoria_harbour",
    "zhangjiajie", "kyoto", "dongbei_lunar_new_year", "newyear",
}
SCENES_IDLE = {"desert_dunes", "dongbei_lunar_new_year", "newyear", "town"}


def capture_scene(page, sid: str, url: str, out_webp: Path):
    page.set_viewport_size({"width": W * 2, "height": H * 2})
    # Allow simulated 24-hour clock sweep via window.__sdSimHour
    page.add_init_script("""
        (() => {
            const RealDate = Date;
            window.__sdSimHour = null;
            class SimDate extends RealDate {
                getHours() {
                    if (typeof window.__sdSimHour === 'number') return Math.floor(window.__sdSimHour) % 24;
                    return super.getHours();
                }
                getMinutes() {
                    if (typeof window.__sdSimHour === 'number') return Math.floor((window.__sdSimHour % 1) * 60);
                    return super.getMinutes();
                }
            }
            window.Date = SimDate;
        })();
    """)
    page.goto(url, wait_until="networkidle", timeout=30000)
    time.sleep(1.2)  # let initial particles/shaders settle

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "image2pipe", "-vcodec", "png", "-r", str(FPS),
        "-i", "-",
        "-vf", f"scale={W}:{H}:flags=lanczos",
        "-c:v", "libwebp", "-lossless", "0", "-compression_level", "4",
        "-q:v", "68", "-loop", "0", "-an",
        str(out_webp),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    interval = 1.0 / FPS
    has_24h = sid in SCENES_24H
    has_idle = sid in SCENES_IDLE
    for f_idx in range(FRAMES):
        t0 = time.perf_counter()
        u = f_idx / FRAMES
        if has_24h:
            sim_hour = (12.0 + u * 24.0) % 24.0
            page.evaluate("(h) => { window.__sdSimHour = h; }", sim_hour)
        if has_idle and f_idx == FRAMES // 2:
            payload = {"idleSeconds": 90, "muteAudio": True, "audioVolume": 0}
            if sid == "newyear":
                payload["previewMidnight"] = True
            elif sid in ("town", "dongbei_lunar_new_year"):
                payload["fireworkShow"] = 1
            page.evaluate("(p) => window.dispatchEvent(new MessageEvent('message', { data: p }))", payload)
        png_bytes = page.screenshot(type="png")
        proc.stdin.write(png_bytes)
        elapsed = time.perf_counter() - t0
        if elapsed < interval:
            time.sleep(interval - elapsed)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg exited with {rc}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--packs", required=True, help="Path to seasonaldesktop/Packs directory")
    parser.add_argument("--out", default="thumbs", help="Output thumbs directory")
    parser.add_argument("--only", nargs="*", help="Optional subset of scene IDs")
    args = parser.parse_args()

    packs_dir = Path(args.packs).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    scenes = discover_scenes(packs_dir)
    if args.only:
        scenes = {k: v for k, v in scenes.items() if k in set(args.only)}

    httpd, port = start_server(packs_dir)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True, args=["--mute-audio"])
            page = browser.new_page()
            for sid, rel in sorted(scenes.items()):
                url = f"http://127.0.0.1:{port}/{rel}?sdPreview=1"
                out_webp = out_dir / f"thumb_{sid}.webp"
                print(f"Capturing {sid} -> {out_webp.name} ...")
                capture_scene(page, sid, url, out_webp)
            browser.close()
    finally:
        httpd.shutdown()
    print(f"Captured {len(scenes)} animated WebP thumbnails.")


if __name__ == "__main__":
    main()
