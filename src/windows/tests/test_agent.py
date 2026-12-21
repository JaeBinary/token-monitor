"""Unit tests for src/windows/agent.py (run: python -I -m unittest discover -s src/windows/tests)."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent as ta  # noqa: E402


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def claude_line(ts, msg_id="msg_1", req="req_1", out=10, model="claude-opus-5-5", **usage):
    u = {"input_tokens": 3, "output_tokens": out, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000}
    u.update(usage)
    return json.dumps({"type": "assistant", "timestamp": iso(ts), "sessionId": "s1", "cwd": "C:\\work\\demo",
                       "requestId": req, "message": {"id": msg_id, "model": model, "usage": u}})


def codex_record(ts, rid, inp=1000, cached=800, out=50, reasoning=10, model="gpt-test"):
    return json.dumps({"type": "token_usage_record", "timestamp": iso(ts), "payload": {
        "response_id": rid, "session_id": "c1", "model": model,
        "usage": {"input_tokens": inp, "cached_input_tokens": cached, "cache_write_input_tokens": 0,
                  "output_tokens": out, "reasoning_output_tokens": reasoning, "total_tokens": inp + out}}})


def codex_count(ts, total, used=40.0, resets=2_000_000_000):
    return json.dumps({"type": "event_msg", "timestamp": iso(ts), "payload": {
        "type": "token_count",
        "info": {"total_token_usage": {"input_tokens": total - 5, "cached_input_tokens": 0, "output_tokens": 5,
                                       "reasoning_output_tokens": 0, "total_tokens": total}},
        "rate_limits": {"plan_type": "prolite", "primary": {"used_percent": used, "window_minutes": 10080, "resets_at": resets},
                        "secondary": None}}})


class LogDir:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def write(self, rel, *lines, end="\n"):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + end)
        return path


class ClaudeParsing(unittest.TestCase):
    def setUp(self):
        self.logs = LogDir()
        self.store = ta.Store()
        self.tailer = ta.Tailer(self.logs.root, self.store.claude_line)
        self.now = time.time()

    def tearDown(self):
        self.logs.tmp.cleanup()

    def read(self):
        self.tailer.scan(0)
        self.tailer.drain()

    @unittest.skipUnless(os.name == "nt", "Windows long path")
    def test_long_desktop_subagent_path(self):
        sub = ta.windows_long_path(self.logs.root) / ("p" * 115) / ("s" * 45) / "subagents"
        sub.mkdir(parents=True)
        path = sub / ("agent-" + "a" * 104 + ".jsonl")
        try:
            path.write_text(claude_line(self.now) + "\n", encoding="utf8")
            self.logs.write("short.jsonl", claude_line(self.now, "m2", "r2"))
            self.read()
            self.assertGreater(len(str(path)), 260)
            self.assertEqual(len(self.store.claude), 2)
            self.assertEqual(ta.windows_long_path(path), path)
        finally:
            path.unlink(missing_ok=True)

    def test_duplicate_lines_keep_largest_counts(self):
        self.logs.write("p/a.jsonl", claude_line(self.now, out=8), claude_line(self.now, out=488))
        self.read()
        (event,) = self.store.claude.values()
        self.assertEqual(event.output, 488)
        self.assertEqual(event.total, 3 + 488 + 100 + 1000)
        self.assertEqual(event.project, "demo")

    def test_skips_synthetic_and_other_records(self):
        self.logs.write("p/a.jsonl", claude_line(self.now, model="<synthetic>"),
                        json.dumps({"type": "user", "message": {"usage": {}}}), "not json")
        self.read()
        self.assertEqual(self.store.claude, {})

    def test_subagent_files_and_partial_lines(self):
        line = claude_line(self.now, msg_id="m2", req="r2")
        path = self.logs.write("p/s/subagents/agent-1.jsonl", line[:40], end="")
        self.read()
        self.assertEqual(self.store.claude, {})
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line[40:] + "\n")
        self.assertTrue(self.tailer.poll())
        self.assertEqual(len(self.store.claude), 1)


class CodexParsing(unittest.TestCase):
    def setUp(self):
        self.logs = LogDir()
        self.store = ta.Store()
        self.tailer = ta.Tailer(self.logs.root, self.store.codex_line)
        self.now = time.time()

    def tearDown(self):
        self.logs.tmp.cleanup()

    def read(self):
        self.tailer.scan(0)
        self.tailer.drain()

    def test_records_are_normalized_and_limits_kept(self):
        meta = json.dumps({"type": "session_meta", "timestamp": iso(self.now), "payload": {"id": "c1", "cwd": "/w/api"}})
        self.logs.write("2026/12/20/r.jsonl", meta, codex_record(self.now, "resp_1"), codex_record(self.now, "resp_1"),
                        codex_count(self.now, 1050, used=75.0))
        self.read()
        (event,) = self.store.codex_events()
        self.assertEqual((event.input, event.cache_read, event.output, event.reasoning), (200, 800, 50, 10))
        self.assertEqual(event.total, 1050)
        self.assertEqual(event.project, "api")
        (window,) = self.store.codex_limits["windows"]
        self.assertEqual((window["kind"], window["usedPercent"]), ("7d", 75.0))
        self.assertEqual(self.store.codex_limits["plan"], "prolite")
        self.assertEqual(self.store.codex_limits["source"], "log")

    def test_old_logs_fall_back_to_cumulative_totals(self):
        self.logs.write("2026/12/20/old.jsonl", codex_count(self.now, 100), codex_count(self.now + 1, 100),
                        codex_count(self.now + 2, 350))
        self.read()
        self.assertEqual(sorted(e.total for e in self.store.codex_events()), [100, 250])

    def test_fallback_is_dropped_once_records_appear(self):
        path = self.logs.write("2026/12/20/mixed.jsonl", codex_count(self.now, 100))
        self.read()
        self.assertEqual(len(self.store.codex_events()), 1)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(codex_record(self.now + 5, "resp_9") + "\n")
        self.tailer.poll()
        self.assertEqual([e.total for e in self.store.codex_events()], [1050])

    def test_older_limits_do_not_replace_newer(self):
        self.logs.write("a.jsonl", codex_count(self.now, 10, used=80.0), codex_count(self.now - 60, 20, used=10.0))
        self.read()
        self.assertEqual(self.store.codex_limits["windows"][0]["usedPercent"], 80.0)


FAKE_APP_SERVER = r'''
import json, sys
def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()
snapshot = {"primary": {"usedPercent": 0, "windowDurationMins": 10080, "resetsAt": 2000000000}, "planType": "prolite"}
for line in sys.stdin:
    request = json.loads(line)
    if request.get("method") == "initialize":
        send({"id": request["id"], "result": {}})
    elif request.get("method") == "account/rateLimits/read":
        send({"method": "configWarning", "params": {}})
        send({"id": request["id"], "result": {"rateLimits": snapshot, "rateLimitResetCredits": {"availableCount": 1}}})
        snapshot["primary"]["usedPercent"] = 5
        send({"method": "account/rateLimits/updated", "params": {"rateLimits": snapshot}})
'''


class ClaudeUsage(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time()) - 60
        self.cache = {"accountUuid": "sample", "fetchedAtMs": self.now * 1000,
                      "utilization": {"five_hour": {"utilization": 18, "resets_at": iso(self.now + 600)},
                                      "seven_day": {"utilization": 52, "utilization_precise": 51.1,
                                                    "resets_at": iso(self.now + 86400)}}}
        self.config = {"oauthAccount": {"accountUuid": "sample"}, "cachedUsageUtilization": self.cache}

    def test_usage_cache_wins_over_older_statusline(self):
        store = ta.Store()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "claude.json"
            p.write_text(json.dumps(self.config), encoding="utf8")
            self.assertTrue(store.read_claude_plan(p))
            q = Path(tmp) / "status.json"
            q.write_text(json.dumps({"observedAt": self.now - 30,
                                     "fiveHour": {"usedPercentage": 1, "resetsAt": self.now + 60}}))
            self.assertFalse(store.read_claude_status(q))
        self.assertEqual([w["usedPercent"] for w in store.claude_limits["windows"]], [18, 52])
        self.assertEqual(store.claude_limits["source"], "claude-usage")
        self.assertTrue(store.update_limits(ta.limits_record("statusline", self.now + 5,
                                                             [ta.limit_window(19, 300, self.now + 60)])))
        self.assertFalse(store.update_limits(ta.cached_claude_limits(self.config)))

    def test_account_timestamp_and_missing_windows(self):
        self.cache["accountUuid"] = "different"
        self.assertIsNone(ta.cached_claude_limits(self.config))
        self.cache["accountUuid"] = "sample"
        self.cache["utilization"]["five_hour"]["resets_at"] = None
        self.assertEqual(len(ta.cached_claude_limits(self.config)["windows"]), 1)
        self.cache["fetchedAtMs"] = "invalid"
        self.assertIsNone(ta.cached_claude_limits(self.config))

    def test_refresh_only_when_opted_in_and_stale(self):
        store = ta.Store()
        store.claude_account = "sample"
        memory = ta.ClaudeRefresh()
        memory.exe = Path(sys.executable)
        with mock.patch.object(ta.threading, "Thread") as thread:
            memory.maybe_start(self.now, store, {"claudeLimits": False})
            thread.assert_not_called()
            store.update_limits(ta.cached_claude_limits(self.config))
            memory.maybe_start(self.now + 61, store, {"claudeLimits": True})
            thread.assert_not_called()
            memory.maybe_start(self.now + 310, store, {"claudeLimits": True})
            memory.maybe_start(self.now + 311, store, {"claudeLimits": True})
            thread.return_value.start.assert_called_once()


class Limits(unittest.TestCase):
    def test_claude_status_line_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "claude-status.json"
            path.write_text(json.dumps({"observedAt": 1.0, "sevenDay": {"usedPercentage": 8, "resetsAt": 300},
                                        "fiveHour": {"usedPercentage": 43, "resetsAt": 200}}), encoding="utf-8")
            store = ta.Store()
            self.assertTrue(store.read_claude_status(path))
            self.assertFalse(store.read_claude_status(path))      # unchanged file
        self.assertEqual([(w["kind"], w["usedPercent"]) for w in store.claude_limits["windows"]], [("5h", 43), ("7d", 8)])

    def test_claude_plan_from_account(self):
        cases = [({"organizationType": "claude_team", "seatTier": "team_standard"}, "team"),
                 ({"organizationType": "claude_team", "seatTier": "team_premium"}, "team_premium"),
                 ({"organizationType": "claude_max", "organizationRateLimitTier": "default_claude_max_20x"}, "max_20x"),
                 ({"organizationType": "claude_pro"}, "pro"), ({}, None), (None, None)]
        for account, plan in cases:
            self.assertEqual(ta.claude_plan_id(account), plan)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".claude.json"
            path.write_text(json.dumps({"oauthAccount": cases[0][0]}), encoding="utf-8")
            store = ta.Store()
            self.assertTrue(store.read_claude_plan(path))
            self.assertFalse(store.read_claude_plan(path))        # unchanged file
        self.assertIsNone(ta.build_snapshot(store, time.time(), "pc")["claude"]["limits"])
        store.claude_limits = ta.limits_record("statusline", 1.0, [ta.limit_window(10, 300, 2e9)])
        self.assertEqual(ta.build_snapshot(store, time.time(), "pc")["claude"]["limits"]["plan"], "team")

    def test_app_server_reading_and_update_notification(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = Path(tmp) / "fake_app_server.py"
            server.write_text(FAKE_APP_SERVER, encoding="utf-8")
            reader = ta.CodexLimitReader([sys.executable, "-I", str(server)], interval=60)
            reader.start()
            self.assertTrue(reader.wait_first(10))
            deadline = time.time() + 10
            while time.time() < deadline and reader.latest["windows"][0]["usedPercent"] != 5:
                time.sleep(0.05)
        limits = reader.latest
        self.assertEqual(limits["windows"][0]["usedPercent"], 5)
        self.assertEqual((limits["source"], limits["plan"], limits["resetCredits"]), ("server", "prolite", 1))
        self.assertGreaterEqual(reader.changes, 2)

    def test_snapshot_prefers_the_fresher_codex_reading(self):
        now = time.time()
        store = ta.Store()
        store.codex_limits = ta.limits_record("log", now - 3600, [ta.limit_window(75, 10080, now + 86400)])
        server = ta.limits_record("server", now - 30, [ta.limit_window(0, 10080, now + 7 * 86400)])
        self.assertEqual(ta.build_snapshot(store, now, "pc", server)["codex"]["limits"]["source"], "server")
        self.assertEqual(ta.build_snapshot(store, now, "pc", None)["codex"]["limits"]["source"], "log")


class Summary(unittest.TestCase):
    def event(self, ts, total=100, session="s"):
        return ta.Event(ts, "m", session, "proj", input=total)

    def test_series_today_and_burn(self):
        now = ta.local_midnight(time.time()) + 12 * 3600 + 30   # 12:00:30 today
        events = [self.event(now - 5), self.event(now - 65), self.event(now - 3600 * 13, total=7)]
        s = ta.summarize(events, now, with_block=False)
        self.assertEqual(s["series"][-1], 100)
        self.assertEqual(s["series"][-2], 100)
        self.assertEqual(s["today"]["total"], 200)
        self.assertEqual(s["week"][-1]["total"], 200)
        self.assertEqual(s["burnPerMin"], 20)
        self.assertEqual(len(s["active"]), 1)
        self.assertNotIn("project", s["active"][0])                 # folder names stay on the PC

    def test_block_starts_at_hour_and_resets_after_gap(self):
        hour = 1_800_000_000 - 1_800_000_000 % 3600
        events = [self.event(hour + 600), self.event(hour + 3 * 3600), self.event(hour + 9 * 3600 + 1200)]
        block = ta.current_block(events, hour + 9 * 3600 + 1800)
        self.assertEqual(block["start"], hour + 9 * 3600)
        self.assertEqual(block["end"], hour + 14 * 3600)
        self.assertEqual(block["total"], 100)
        self.assertIsNone(ta.current_block(events, hour + 15 * 3600))


class Push(unittest.TestCase):
    def test_no_cleartext_or_legacy_bearer_fallback(self):
        for url in ["http://127.0.0.1:9000", "https://127.0.0.1:9000", "tls://example.com:9000"]:
            with self.assertRaises(ValueError):
                ta.Pusher(url, "old-token")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent.json"
            path.write_text('{"front":"http://10.0.0.1:9000","key":"legacy"}')
            with self.assertRaises(ValueError):
                ta.load_config(path)


if __name__ == "__main__":
    unittest.main()
