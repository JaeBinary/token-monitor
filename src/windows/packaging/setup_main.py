"""token-monitor-setup.exe: installs Token Monitor for the current Windows user, then opens its window.

The payload is the program folder (src/windows/packaging/tokenmonitor.spec): token-monitor.exe (the window),
token-monitor-agent.exe and token-monitor-cli.exe. It goes to %LOCALAPPDATA%\\Programs\\TokenMonitor, so no
administrator rights are needed, and a newer setup replaces it in place. The setup has no window of its own
and reports a failure in a message box. With arguments it runs token-monitor-cli.exe with them instead of
opening the window, e.g. pair --code 123456.
"""

import ctypes
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

NO_WINDOW = 0x08000000
RUNNING = ("token-monitor.exe", "token-monitor-agent.exe", "TokenMonitor.exe", "TokenMonitorAgent.exe")


def retry(action, attempts: int = 10) -> None:
    """A status line run or a closing program can hold the folder for a moment."""
    for attempt in range(attempts):
        try:
            action()
            return
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.5)


def install(target: Path, payload: Path) -> None:
    staging = target.with_name(target.name + ".new")
    old = target.with_name(target.name + ".old")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    with zipfile.ZipFile(payload) as archive:
        archive.extractall(staging)
    # Running copies keep their files open; token-monitor-cli.exe install starts the new agent afterwards.
    for name in RUNNING:
        subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True, creationflags=NO_WINDOW)
    if target.exists():
        retry(lambda: target.rename(old))
    try:
        retry(lambda: staging.rename(target))
    except OSError:
        if old.exists():
            old.rename(target)                      # put the previous version back
        raise
    shutil.rmtree(old, ignore_errors=True)


def main() -> int:
    target = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "TokenMonitor"
    payload = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "payload.zip"
    try:
        install(target, payload)
    except OSError as err:
        ctypes.windll.user32.MessageBoxW(None, f"설치하지 못했습니다.\n\n{err}\n\n열려 있는 Token Monitor를 닫고 "
                                         "다시 실행하세요.", "Token Monitor 설치", 0x10)
        return 1
    cli = str(target / "token-monitor-cli.exe")
    subprocess.run([cli, "install"], creationflags=NO_WINDOW)     # Start menu, Settings > Apps, agent restart
    if sys.argv[1:]:
        return subprocess.call([cli, *sys.argv[1:]], creationflags=NO_WINDOW)
    subprocess.Popen([str(target / "token-monitor.exe")], close_fds=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
