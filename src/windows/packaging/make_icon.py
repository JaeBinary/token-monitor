"""Writes the Token Monitor .ico for the executables from src/windows/icon.py: make_icon.py <out.ico>"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

import icon  # noqa: E402

app = QGuiApplication(sys.argv[:1])
icon.write_ico(Path(sys.argv[1]))
