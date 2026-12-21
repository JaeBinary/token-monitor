"""Tests for pairing and setup (src/windows/pairing.py, src/windows/control.py) against a fake Front."""

import socket
import ssl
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
import secure
import agent


class Pairing(unittest.TestCase):
    def test_only_known_front_can_change_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent.json"
            path.write_text('{"codexLimits":false,"key":"legacy","frontId":"public"}')
            pairing.save_pairing(path, {"host": "10.0.0.5", "name": "GW-Front"}, "sealed")
            cfg = pairing.load_config(path)
            self.assertFalse(cfg["codexLimits"])
            self.assertNotIn("key", cfg)
            self.assertNotIn("frontId", cfg)
            with mock.patch.object(pairing, "discover", return_value=[{"host":"10.0.0.8","name":"GW-Front"}]) as find:
                self.assertIsNone(pairing.relocate(path,"stale",cfg["front"]))
                self.assertEqual(pairing.relocate(path,"sealed",cfg["front"]), "tls://10.0.0.8:9000")
                self.assertEqual(find.call_args.kwargs["credentials"], "sealed")

    def test_wrong_code_fails_before_link_creation(self):
        with self.assertRaises(pairing.PairError):
            pairing.pair("127.0.0.1", "", confirm=lambda _: True)


@unittest.skipUnless(sys.platform == "win32", "DPAPI")
class MutualTLS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization as ser
        from cryptography.hazmat.primitives.asymmetric import ec
        cls.pc = secure.create_identity()
        cls.other = secure.create_identity()
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Test Front")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
        cls.leaf = cert.public_bytes(ser.Encoding.DER)
        cls.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        cls.ctx.verify_mode = ssl.CERT_REQUIRED
        cls.ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        cls.ctx.load_verify_locations(cadata=cls.pc["pem"].split("-----BEGIN ENCRYPTED")[0])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "test.pem"
            p.write_bytes(cert.public_bytes(ser.Encoding.PEM) + key.private_bytes(
                ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.BestAvailableEncryption(b"test")))
            cls.ctx.load_cert_chain(p, password="test")
        cls.link = secure.seal(cls.pc, cls.leaf)

    def start_server(self, mode):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen()
        server.settimeout(4)
        self.port = server.getsockname()[1]
        self.url = "tls://127.0.0.1:" + str(self.port)
        self.requests = []

        def respond():
            try:
                with server, server.accept()[0] as s, self.ctx.wrap_socket(s, server_side=True) as c:
                    c.settimeout(3)
                    data = self.read(c)
                    self.requests.append(data)
                    if mode == "pair":
                        secure.send(c, dict(protocol=secure.PROTOCOL, status="compare"))
                        choice = self.read(c)
                        if choice.get("approved"):
                            secure.send(c, dict(protocol=secure.PROTOCOL, status="paired"))
                    else:
                        secure.send(c, dict(protocol=secure.PROTOCOL, status="accepted"))
            except (OSError, ValueError):
                pass
        self.thread = threading.Thread(target=respond, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 5)

    @staticmethod
    def read(c):
        with c.makefile("rb") as f:
            n = int.from_bytes(f.read(4), "big")
            return json.loads(f.read(n))

    def test_real_mtls_delivery(self):
        self.start_server("data")
        self.assertTrue(agent.Pusher(self.url, self.link).push({"v":1}))
        self.assertEqual(self.requests, [{"type":"snapshot","data":{"v":1}}])

    def test_foreign_client_rejected(self):
        self.start_server("data")
        self.assertFalse(agent.Pusher(self.url, secure.seal(self.other, self.leaf)).push({"v":1}))
        self.assertFalse(self.requests)

    def test_foreign_server_gets_no_data(self):
        self.start_server("data")
        wrong = ssl.PEM_cert_to_DER_cert(self.other["pem"].split("-----BEGIN ENCRYPTED")[0])
        self.assertFalse(agent.Pusher(self.url, secure.seal(self.pc, wrong)).push({"v":1}))
        self.assertFalse(self.requests)

    def test_enrollment_requires_both_approvals(self):
        for allowed in (True, False):
            self.start_server("pair")
            def confirm(number):
                self.assertEqual(number, secure.comparison(self.leaf, self.pc["client"]))
                return allowed
            with mock.patch.object(secure, "create_identity", return_value=self.pc):
                def pair():
                    return pairing.pair("127.0.0.1", "123456", confirm=confirm, port=self.port)
                if allowed:
                    self.assertEqual(secure.unseal(pair())["client"], self.pc["client"])
                else:
                    with self.assertRaises(pairing.PairError):
                        pair()
            self.thread.join(4)

    def test_enrollment_never_transmits_usage(self):
        with self.assertRaises(ValueError):
            secure.Link(self.pc, enrollment=True).request("127.0.0.1", 9000, {"type":"snapshot"}, 1)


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
