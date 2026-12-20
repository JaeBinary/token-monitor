"""Tests for pairing and setup (src/windows/pairing.py, src/windows/control.py) against a fake Front."""

import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pairing  # noqa: E402
import control  # noqa: E402


class FakeFront(http.server.BaseHTTPRequestHandler):
    code = "123456"
    keys: list = []

    def do_GET(self):
        if self.path != "/v1/hello":
            self.send_error(404)
            return
        body = json.dumps({"app": "tokenmonitor", "id": "front-1", "name": "JBK-Front", "paired": False,
                           "pairing": True}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if data.get("code") != self.code:
            self.send_response(403)
        else:
            self.keys.append(data["key"])
            self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


class Pairing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeFront)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_discover_finds_the_front_only(self):
        found = pairing.discover(["127.0.0.1", "127.0.0.2"], port=self.port, timeout=1)
        self.assertEqual([(f["host"], f["name"], f["id"]) for f in found], [("127.0.0.1", "JBK-Front", "front-1")])

    def test_pair_sends_a_new_key_and_reports_a_wrong_code(self):
        key = pairing.pair("127.0.0.1", "123 456", port=self.port)
        self.assertRegex(key, r"^[A-Za-z0-9_-]{24,128}$")
        self.assertEqual(FakeFront.keys[-1], key)
        with self.assertRaisesRegex(pairing.PairError, "코드가 맞지 않습니다"):
            pairing.pair("127.0.0.1", "000000", port=self.port)

    def test_save_pairing_keeps_options_and_relocate_follows_the_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent.json"
            path.write_text(json.dumps({"codexLimits": False, "front": "http://10.0.0.9:9000"}), encoding="utf-8")
            pairing.save_pairing(path, {"host": "10.0.0.5", "id": "front-1", "name": "JBK-Front"}, "k" * 30)
            cfg = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((cfg["codexLimits"], cfg["front"], cfg["frontId"]), (False, "http://10.0.0.5:9000", "front-1"))

            url = f"http://127.0.0.1:{self.port}"
            self.assertEqual(pairing.relocate(path, "front-1", cfg["front"] + "/v1/snapshot", ["127.0.0.1"], self.port), url)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["front"], url)
            self.assertIsNone(pairing.relocate(path, "front-1", url + "/v1/snapshot", ["127.0.0.1"], self.port))
            self.assertIsNone(pairing.relocate(path, "other-front", url, ["127.0.0.1"], self.port))


class SourceAgent(unittest.TestCase):
    def test_stop_filter_only_matches_token_monitor(self):
        pattern = re.compile(control.source_agent_pattern(), re.IGNORECASE)
        self.assertRegex(subprocess.list2cmdline(control.agent_command()), pattern)
        self.assertRegex(r'pythonw.exe -I "C:\old source\agent\token_agent.py"', pattern)
        self.assertNotRegex(r'pythonw.exe -I C:\other\windows\agent.py', pattern)
        self.assertNotRegex(r'pythonw.exe -I C:\other\windows\agent.py --config C:\other\agent.json', pattern)


class StatusLine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.tmp.name})
        self.env.start()
        self.path = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_states(self):
        self.assertEqual(control.statusline_state({}), "none")
        self.assertEqual(control.statusline_state({"statusLine": {"command": control.statusline_command()}}), "ours")
        self.assertEqual(control.statusline_state({"statusLine": {"command": "python -I other/windows/cli.py statusline"}}), "other")
        self.assertEqual(control.statusline_state({"statusLine": {"command": "node token-monitor-custom.js"}}), "other")
        self.assertEqual(control.statusline_state({"statusLine": {"command": "python -I x/claude_statusline.py"}}), "ours")
        self.assertEqual(control.statusline_state({"statusLine": {"command": '"C:/P/TokenMonitor.exe" statusline'}}), "ours")
        self.assertEqual(control.statusline_state({"statusLine": {"command": '"C:/P/token-monitor-cli.exe" statusline'}}), "ours")
        self.assertEqual(control.statusline_state({"statusLine": {"command": "ccusage statusline"}}), "other")

    def test_statusline_recognizes_both_source_layouts(self):
        for path in ("token-monitor/windows", "token-monitor/src/windows"):
            with self.subTest(path=path):
                command = f'python -I "C:/work/{path}/cli.py" statusline'
                self.assertEqual(control.statusline_state({"statusLine": {"command": command}}), "ours")
        other = r'python -I "C:\work\other\src\windows\cli.py" statusline'
        self.assertEqual(control.statusline_state({"statusLine": {"command": other}}), "other")

    def test_apply_keeps_other_settings_and_removes_only_its_own(self):
        self.path.write_text(json.dumps({"model": "opus", "statusLine": {"type": "command", "command": "ccusage"}}), encoding="utf-8")
        control.apply_statusline(False)                     # someone else's status line stays
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["statusLine"]["command"], "ccusage")
        control.apply_statusline(True)
        settings = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["statusLine"]["command"], control.statusline_command())
        self.assertTrue((Path(self.tmp.name) / "settings.json.tokenmonitor.bak").exists())
        control.apply_statusline(False)
        self.assertNotIn("statusLine", json.loads(self.path.read_text(encoding="utf-8")))

    def test_link_state_reads_the_last_change_in_the_agent_log(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp.name}):
            self.assertEqual(control.link_state(), (None, ""))
            log = Path(self.tmp.name) / "TokenMonitor" / "agent.log"
            log.parent.mkdir()
            log.write_text("2026-12-20 20:42:14,674 WARNING Front unreachable (timed out): http://x\n"
                           "2026-12-20 20:43:28,375 INFO Front reachable: http://x\n"
                           "2026-12-20 20:44:00,000 INFO Codex limits from the app-server: x\n", encoding="utf-8")
            self.assertEqual(control.link_state(), (True, "20:43"))

    def test_a_broken_settings_file_is_not_overwritten(self):
        self.path.write_text("{ not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            control.apply_statusline(True)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{ not json")


class Removal(unittest.TestCase):
    def test_removal_never_deletes_the_whole_folder(self):
        folder = Path(r"C:\Users\someone\Downloads")             # files unpacked into a folder with other things
        with mock.patch.object(control, "HERE", folder):
            for keep in (True, False):
                command = control.removal_command(keep_data=keep)
                self.assertNotIn(f'/s /q "{folder}"', command)
                self.assertIn(f'rmdir /s /q "{folder / "_internal"}"', command)
                self.assertIn(f'rmdir "{folder}"', command)              # without /s: only when empty
                self.assertEqual("claude-status.json" in command, not keep)


if __name__ == "__main__":
    unittest.main()
