# PyInstaller spec for the PC program folder, sharing one Python runtime:
#   token-monitor.exe        the window (desktop.py, Qt Widgets)
#   token-monitor-agent.exe  the background agent (agent.py), no window
#   token-monitor-cli.exe    console (cli.py): Claude Code status line, status, pairing, removal
# A folder rather than one file: the status line runs on every Claude Code update, and a one-file build
# unpacks itself on each start. src/scripts/build-windows.ps1 runs this spec, then wraps the folder into the setup.
import os
import sys

sys.path.insert(0, SPECPATH)
from versioninfo import version_info  # noqa: E402

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", "..", ".."))
SOURCE = os.path.join(ROOT, "src", "windows")
ICON = os.path.join(os.environ["TOKEN_MONITOR_BUILD"], "token-monitor.ico")
FONTS = [(os.path.join(ROOT, "assets", "fonts", name), "fonts")
         for name in ("Pretendard-Regular.ttf", "Pretendard-Medium.ttf", "Pretendard-SemiBold.ttf",
                      "Pretendard-Bold.ttf", "OFL.txt")]
NO_QT = ["tkinter", "PySide6", "shiboken6"]

gui = Analysis([os.path.join(SOURCE, "desktop.py")], pathex=[SOURCE], datas=FONTS, excludes=["tkinter"])
gui.datas = [d for d in gui.datas if "/translations/" not in d[0].replace("\\", "/")]   # the text is Korean in code
cli = Analysis([os.path.join(SOURCE, "cli.py")], pathex=[SOURCE], excludes=NO_QT)
agent = Analysis([os.path.join(SOURCE, "agent.py")], pathex=[SOURCE], excludes=NO_QT)


def program(analysis, name, console, description):
    return EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True, name=name, console=console,
               upx=False, icon=ICON, version=version_info(description, name + ".exe"))


COLLECT(program(gui, "token-monitor", False, "Token Monitor"), gui.binaries, gui.datas,
        program(cli, "token-monitor-cli", True, "Token Monitor 명령줄"), cli.binaries, cli.datas,
        program(agent, "token-monitor-agent", False, "Token Monitor 에이전트"), agent.binaries, agent.datas,
        name="TokenMonitor", upx=False)
