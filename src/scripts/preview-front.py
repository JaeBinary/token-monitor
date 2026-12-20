"""Renders the dashboard on the PC the way JBK-Front shows it (800 x 1280 px, scale 1.75).

    python -I src/scripts/preview-front.py         # live snapshot from src/windows/agent.py --print
    python -I src/scripts/preview-front.py --demo  # made-up limits covering every pace state
    python -I src/scripts/preview-front.py --dark  # either of the above in the dark theme

Writes .local/build/preview-shots/<live|demo>[-dark].png using headless Edge (or Chrome).
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src"
OUT = ROOT / ".local" / "build" / "preview"
BROWSERS = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")]


def demo_snapshot() -> dict:
    now = time.time()

    def window(kind, minutes, used, left_minutes):
        return {"kind": kind, "usedPercent": used, "windowMinutes": minutes, "resetsAt": now + left_minutes * 60}

    def tool(windows, total, **extra):
        return {"limits": {"source": "demo", "observedAt": now, "windows": windows, **extra},
                "today": {"total": total}, "active": [{"project": "demo"}], "lastModel": "claude-opus-5-5"}

    return {"v": 1, "sentAt": now,
            "claude": tool([window("5h", 300, 72, 180), window("7d", 10080, 30, 5040)], 40_520_000, plan="team"),
            "codex": tool([window("5h", 300, 0, 300), window("7d", 10080, 96, 2000)], 1_250_000, plan="prolite", resetCredits=1)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--dark", action="store_true")
    args = parser.parse_args()
    theme = "dark" if args.dark else "light"
    if args.demo:
        snapshot = demo_snapshot()
    else:
        printed = subprocess.run([sys.executable, "-I", str(SOURCE / "windows" / "agent.py"), "--print"],
                                 capture_output=True, text=True, encoding="utf-8", check=True)
        snapshot = json.loads(printed.stdout)

    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SOURCE / "android" / "assets" / "ui", OUT)
    (OUT / "fonts").mkdir()
    for font in ("Pretendard-Regular.ttf", "Pretendard-Medium.ttf", "Pretendard-SemiBold.ttf", "Pretendard-Bold.ttf"):
        shutil.copy(ROOT / "assets" / "fonts" / font, OUT / "fonts")
    (OUT / "icons").mkdir()
    for icon in ("claude-96.png", "codex-96.png"):
        shutil.copy(ROOT / "assets" / "icons" / icon, OUT / "icons")

    page = (OUT / "index.html").read_text(encoding="utf-8")
    # Headless browsers will not open a window narrower than ~500 px, so pin the device's
    # 457 x 731 CSS px viewport for the page and crop the capture afterwards.
    device = ("<script>Object.defineProperty(window,'innerWidth',{get:()=>457.14});"
              "Object.defineProperty(window,'innerHeight',{get:()=>731.43});</script>"
              "<style>#stage{left:228.57px!important;top:365.71px!important}</style>")
    feed = (f"<script>TokenMonitor.status(JSON.stringify({{address:'192.168.1.10',port:9000,keySet:true,theme:'{theme}'}}));"
            f"TokenMonitor.snapshot({json.dumps(json.dumps(snapshot))});</script>")
    page = page.replace("</head>", device + "\n</head>").replace("</body>", feed + "\n</body>")
    (OUT / "preview.html").write_text(page, encoding="utf-8")

    browser = next((b for b in BROWSERS if b.exists()), None)
    if not browser:
        print("No Edge or Chrome found; open", OUT / "preview.html")
        return 1
    shots = OUT.parent / "preview-shots"
    shots.mkdir(exist_ok=True)
    shot = shots / f"{'demo' if args.demo else 'live'}{'-dark' if args.dark else ''}.png"
    subprocess.run([str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--force-device-scale-factor=1.75", "--window-size=520,732", "--virtual-time-budget=3000",
                    f"--screenshot={shot}", (OUT / "preview.html").as_uri()],
                   cwd=OUT, check=True, capture_output=True)
    crop = ("Add-Type -AssemblyName System.Drawing;"
            f"$s=[System.Drawing.Bitmap]::new('{shot}');"
            "$d=$s.Clone([System.Drawing.Rectangle]::new(0,0,800,1280),$s.PixelFormat);$s.Dispose();"
            f"$d.Save('{shot}');$d.Dispose()")
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", crop], check=True, capture_output=True)
    print(shot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
