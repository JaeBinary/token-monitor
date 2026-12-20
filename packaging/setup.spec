# PyInstaller spec for token-monitor-setup.exe: one file holding setup_main.py and the zipped program folder.
import os
import sys

sys.path.insert(0, SPECPATH)
from versioninfo import version_info  # noqa: E402

WORK = os.environ["TOKEN_MONITOR_BUILD"]

setup = Analysis([os.path.join(SPECPATH, "setup_main.py")], datas=[(os.path.join(WORK, "payload.zip"), ".")],
                 excludes=["tkinter"])
EXE(PYZ(setup.pure), setup.scripts, setup.binaries, setup.datas, [], name="token-monitor-setup", console=False,
    upx=False, icon=os.path.join(WORK, "token-monitor.ico"), version=version_info("Token Monitor 설치", "token-monitor-setup.exe"))
