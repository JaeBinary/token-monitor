"""Tests for the desktop window (agent/desktop.py) without a screen; skipped where PySide6 is not installed."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed; build-pc.ps1 runs these with it")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desktop
        cls.desktop = desktop
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = self.desktop.Monitor(offline=True)

    def tearDown(self):
        self.window.deleteLater()

    def test_code_input_keeps_six_digits(self):
        self.window.code.set_value("12a 34 5678")
        self.assertEqual(self.window.code.value, "123456")

    def test_connect_needs_a_front_and_six_digits(self):
        w = self.window
        w.show_fronts([{"host": "10.0.0.5", "name": "A", "paired": True},
                       {"host": "10.0.0.6", "name": "B", "pairing": True}])
        self.assertEqual(w.selected_front()["host"], "10.0.0.6")       # the Front showing a code is picked
        w.code.set_value("1234")
        self.assertFalse(w.pair_button.isEnabled())
        w.code.set_value("123456")
        self.assertTrue(w.pair_button.isEnabled())
        w.show_fronts([])
        self.assertFalse(w.pair_button.isEnabled())

    def test_status_texts(self):
        w = self.window
        w.apply_status({"name": "JBK-Front", "host": "10.0.0.6", "reply": None, "running": True,
                        "link": (False, "20:42"), "line": "other", "autostart": False})
        self.assertEqual(w.pill.text, "Front 응답 없음")
        self.assertIn("20:42부터 전송하지 못하고", w.agent_detail.text())
        self.assertEqual((w.line_pill.text, w.line_button.text()), ("다른 프로그램", "설정"))
        self.assertFalse(w.autostart.isChecked())
        w.apply_status({"name": "JBK-Front", "host": "10.0.0.6", "reply": {"version": "1.4.0"}, "running": True,
                        "link": (True, "20:46"), "line": "ours", "autostart": True})
        self.assertEqual((w.pill.text, w.line_button.text()), ("실시간 전송 중", "해제"))


if __name__ == "__main__":
    unittest.main()
