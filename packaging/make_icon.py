"""Writes the Token Monitor .ico for the executables from agent/app_icon.py: make_icon.py <out.ico>"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

import app_icon  # noqa: E402

app = QGuiApplication(sys.argv[:1])
app_icon.write_ico(Path(sys.argv[1]))
