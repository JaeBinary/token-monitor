"""Tests for the desktop window (src/windows/desktop.py) without a screen; skipped where PySide6 is not installed."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed; src/scripts/build-windows.ps1 runs these with it")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desktop
        cls.desktop = desktop
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = self.desktop.Monitor(offline=True)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()

    def test_fonts_are_available_from_source_and_packaged_paths(self):
        assets = self.desktop.resource_dir()
        for weight in ("Regular", "Medium", "SemiBold", "Bold"):
            self.assertTrue((assets / "fonts" / f"Pretendard-{weight}.ttf").is_file())
        with mock.patch.object(self.desktop.control, "FROZEN", True), mock.patch.object(sys, "_MEIPASS", "bundle", create=True):
            self.assertEqual(self.desktop.resource_dir(), Path("bundle"))

    def test_code_input_keeps_six_digits(self):
        self.window.code.set_value("12a 34 5678")
        self.assertEqual(self.window.code.value, "123456")

    def test_typing_the_code(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        code = self.window.code
        QTest.keyClicks(code, "12a3456")
        self.assertEqual(code.value, "123456")
        QTest.keyClick(code, Qt.Key.Key_Backspace)
        self.assertEqual(code.value, "12345")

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

    def test_long_list_scrolls_without_shrinking_rows(self):
        w = self.window
        w.show_setup_page()
        w.show()
        fronts = [{"host": f"10.0.0.{i}", "name": f"Front {i}", "pairing": i == 6} for i in range(1, 7)]
        w.show_fronts(fronts)
        self.app.processEvents()
        self.app.processEvents()  # deliver the scroll area's layout request
        self.assertEqual(w.selected_front(), fronts[-1])
        self.assertGreater(w.front_list.verticalScrollBar().maximum(), 0)
        for row in w.fronts:
            self.assertGreaterEqual(row.height(), row.minimumSizeHint().height())
        w.show_fronts(fronts, manual=True)
        self.assertEqual(w.selected_front(), fronts[0])

    def test_pairing_cannot_be_submitted_twice(self):
        w = self.window
        w.show_fronts([{"host": "10.0.0.6", "name": "Front", "pairing": True}])
        w.code.set_value("123456")
        with mock.patch.object(w, "run") as run:
            w.pair()
            w.code.set_value("123456")
            self.assertFalse(w.pair_button.isEnabled())
            w.pair()
            run.assert_called_once()
            done = run.call_args.args[1]
            done(self.desktop.pairing.PairError("코드가 맞지 않습니다."))
            self.assertTrue(w.pair_button.isEnabled())
            self.assertTrue(w.code.isEnabled())

    def test_offline_setup_does_not_read_local_pairing(self):
        with mock.patch.object(self.desktop.control, "paired_front") as paired:
            self.window.show_setup_page()
        paired.assert_not_called()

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
