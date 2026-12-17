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
FPS = 15
SECONDS = 2.4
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


def capture_scene(page, url: str, out_webp: Path):
    page.set_viewport_size({"width": W * 2, "height": H * 2})
    page.goto(url, wait_until="networkidle", timeout=30000)
    time.sleep(1.2)  # let initial particles/shaders settle

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "image2pipe", "-vcodec", "png", "-r", str(FPS),
        "-i", "-",
        "-vf", f"scale={W}:{H}:flags=lanczos",
        "-c:v", "libwebp", "-lossless", "0", "-compression_level", "4",
        "-q:v", "72", "-loop", "0", "-an",
        str(out_webp),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    interval = 1.0 / FPS
    for _ in range(FRAMES):
        t0 = time.perf_counter()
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
                capture_scene(page, url, out_webp)
            browser.close()
    finally:
        httpd.shutdown()
    print(f"Captured {len(scenes)} animated WebP thumbnails.")


if __name__ == "__main__":
    main()
