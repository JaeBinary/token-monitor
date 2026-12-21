"""Token Monitor agent.

Follows the Claude Code and Codex session logs on this PC and pushes a usage
snapshot to the Token Monitor app on the Toss Front whenever a new response is
logged (and every few seconds as a heartbeat). Plan limits come from the Claude
Code status line and from the official `codex app-server`. The transport requires paired TLS certificates.
"""

from __future__ import annotations

import argparse
import glob
import json
import logging
import logging.handlers
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves the script's folder off sys.path
import pairing  # noqa: E402

VERSION = "1.5.0"
CODEX_LIMIT_SECONDS = 60.0  # how often the Codex account limits are read from the app-server
PUSH_TIMEOUT_SECONDS = 8.0  # long enough to ride out TCP retransmits while the Front's radio is briefly away
REDISCOVER_AFTER = 60.0     # pushes failing this long: look for the paired Front at a new address
REDISCOVER_EVERY = 300.0    # and repeat the subnet search no more often than this
HISTORY_DAYS = 8            # events kept in memory: 7-day chart plus today
POLL_SECONDS = 1.0          # how often known files are checked for new lines
SCAN_SECONDS = 5.0          # how often the log folders are searched for new files
HEARTBEAT_SECONDS = 10.0    # push interval when nothing changed
ACTIVE_SECONDS = 10 * 60    # a session stays "active" this long after its last response
BLOCK_SECONDS = 5 * 3600    # Claude usage block, same rule as ccusage
SERIES_MINUTES = 60
LOCK_PORT = 47613           # single-instance guard on 127.0.0.1
READ_CHUNK = 8 << 20        # bytes read from one file per poll


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "TokenMonitor"


def claude_status_file() -> Path:
    """Written by statusline.py when Claude Code runs the CLI's statusline command."""
    return data_dir() / "claude-status.json"


def claude_root() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "projects"


def claude_config_file() -> Path:
    """Claude Code's global config; its oauthAccount block names the subscription."""
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(base) / ".claude.json" if base else Path(os.path.expanduser("~")) / ".claude.json"


def codex_root() -> Path:
    base = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    return Path(base) / "sessions"


def parse_ts(value) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def as_int(value) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def project_name(cwd) -> str:
    if not isinstance(cwd, str) or not cwd:
        return ""
    return cwd.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def limit_window(used, minutes, resets_at) -> dict | None:
    """One plan limit window in the shape the dashboard reads; None when incomplete."""
    if not isinstance(used, (int, float)) or not isinstance(resets_at, (int, float)):
        return None
    kind = {300: "5h", 10080: "7d"}.get(minutes, "custom")
    return {"kind": kind, "usedPercent": used, "windowMinutes": minutes, "resetsAt": resets_at}


def limits_record(source: str, observed_at, windows, **extra) -> dict:
    present = sorted((w for w in windows if w), key=lambda w: w["windowMinutes"] or 0)
    return {"source": source, "observedAt": observed_at, "windows": present, **extra}


def claude_plan_id(account) -> str | None:
    """Plan id for the dashboard, e.g. "team" or "max_20x", from the oauthAccount block of ~/.claude.json.
    Not from .credentials.json, which holds the login tokens as well."""
    if not isinstance(account, dict) or not isinstance(account.get("organizationType"), str):
        return None
    plan = account["organizationType"].removeprefix("claude_")      # claude_pro, claude_max, claude_team, ...
    if plan == "team" and "premium" in str(account.get("seatTier") or ""):
        return "team_premium"
    if plan == "max":
        tier = str(account.get("organizationRateLimitTier") or account.get("userRateLimitTier") or "")
        size = next((s for s in ("20x", "5x") if s in tier), None)
        return f"max_{size}" if size else "max"
    return plan or None


def windows_long_path(root: Path) -> Path:
    """Desktop session directories can put nested subagents past Windows MAX_PATH."""
    if os.name != "nt":
        return root
    name = os.path.abspath(root)
    if name.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(name)
    return Path("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name)


def cached_claude_limits(config: dict) -> dict | None:
    """Use Claude Code's own /usage reading, never the config's unrelated modification time."""
    account = config.get("oauthAccount")
    cache = config.get("cachedUsageUtilization")
    if not isinstance(account, dict) or not isinstance(cache, dict):
        return None
    if not account.get("accountUuid") or account["accountUuid"] != cache.get("accountUuid"):
        return None
    ms = cache.get("fetchedAtMs")
    usage = cache.get("utilization")
    if not isinstance(usage, dict) or not isinstance(ms, (int, float)) or not 0 < ms <= (time.time() + 60) * 1000:
        return None
    observed = ms / 1000
    windows = []
    for key, minutes in (("five_hour", 300), ("seven_day", 10080)):
        value = usage.get(key)
        if not isinstance(value, dict):
            continue
        used = value.get("utilization")  # /usage shows this value, not utilization_precise.
        reset = parse_ts(value.get("resets_at"))
        if isinstance(used, (int, float)) and 0 <= used <= 100 and reset and reset > observed:
            windows.append(limit_window(used, minutes, reset))
    return limits_record("claude-usage", observed, windows) if windows else None


def claude_refresh_enabled(cfg: dict) -> bool:
    """Honor the status-line opt-in. Explicit claudeLimits true/false overrides it."""
    if "claudeLimits" in cfg:
        return cfg["claudeLimits"] is True
    try:
        settings = json.loads((claude_root().parent / "settings.json").read_text(encoding="utf-8"))
        command = settings.get("statusLine", {}).get("command", "")
        return 'token-monitor-cli.exe" statusline' in command.lower()
    except (OSError, ValueError, AttributeError):
        return False


class ClaudeRefresh:
    """Refresh a stale local cache through the native CLI. No prompts or login file access."""
    def __init__(self):
        self.next_try = 0.0
        self.worker = None
        self.exe = Path.home() / ".local" / "bin" / "claude.exe"

    def maybe_start(self, now: float, store, cfg: dict) -> None:
        if now < self.next_try or (self.worker and self.worker.is_alive()):
            return
        self.next_try = now + 60
        limits = store.claude_limits or {}
        observed = limits.get("observedAt") or 0
        expired = any(w["resetsAt"] <= now for w in limits.get("windows", []))
        if not store.claude_account or (not expired and now - observed < 300):
            return
        if not self.exe.is_file() or not claude_refresh_enabled(cfg):
            return
        self.next_try = now + 300
        self.worker = threading.Thread(target=self.refresh, name="claude-usage", daemon=True)
        self.worker.start()

    def refresh(self):
        # Keep the CLI out of the user's working project. Read only its usage cache on the next scan.
        try:
            result = subprocess.run(
                [str(self.exe), "-p", "/usage", "--no-session-persistence", "--output-format", "json",
                 "--strict-mcp-config", "--tools", "", "--permission-mode", "dontAsk", "--setting-sources", "user"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                cwd=data_dir(), timeout=35, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
        logging.warning("Claude /usage refresh unavailable. Keeping the last observed limits.")


@dataclass
class Event:
    """Token usage of one model response."""

    ts: float
    model: str
    session: str
    project: str
    input: int = 0          # input tokens not served from cache
    output: int = 0         # output tokens, reasoning included
    cache_write: int = 0
    cache_read: int = 0
    reasoning: int = 0      # part of output

    @property
    def total(self) -> int:
        return self.input + self.output + self.cache_write + self.cache_read

    def absorb(self, other: Event) -> None:
        # A response is logged again while it streams; the last copy has the largest counts.
        self.input = max(self.input, other.input)
        self.output = max(self.output, other.output)
        self.cache_write = max(self.cache_write, other.cache_write)
        self.cache_read = max(self.cache_read, other.cache_read)
        self.reasoning = max(self.reasoning, other.reasoning)


class CodexFile:
    """Per-file context a Codex rollout needs to interpret its later lines."""

    def __init__(self) -> None:
        self.project = ""
        self.session = ""
        self.model = ""
        self.has_records = False        # newer logs carry one token_usage_record per response
        self.last_total: dict | None = None
        self.fallback: dict[tuple, Event] = {}


class Store:
    """All usage events from the last HISTORY_DAYS days, deduplicated per response."""

    def __init__(self) -> None:
        self.claude: dict[tuple, Event] = {}
        self.codex: dict[tuple, Event] = {}
        self.codex_files: dict[str, CodexFile] = defaultdict(CodexFile)
        self.codex_limits: dict | None = None
        self.claude_limits: dict | None = None
        self.claude_plan: str | None = None
        self.claude_account: str | None = None
        self._account_changed_at = 0.0
        self._status_mtime = 0.0
        self._config_mtime = 0.0

    def read_claude_plan(self, path: Path) -> bool:
        """Re-reads the Claude subscription when Claude Code rewrites its config; True when it changed."""
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        if mtime == self._config_mtime:
            return False
        try:
            with open(path, encoding="utf-8") as fh:
                config = json.load(fh)
                account = config.get("oauthAccount")
                plan = claude_plan_id(account)
                user = account.get("accountUuid") if isinstance(account, dict) else None
        except (OSError, ValueError, AttributeError):
            return False                    # caught mid-write: retried on the next scan
        changed = plan != self.claude_plan
        if self._config_mtime and self.claude_account != user:
            self._account_changed_at = mtime
            self.claude_limits = None
            changed = True
        self._config_mtime = mtime
        self.claude_plan, self.claude_account = plan, user
        return self.update_limits(cached_claude_limits(config)) or changed

    def update_limits(self, reading: dict | None) -> bool:
        if not reading or not reading.get("windows"):
            return False
        observed = reading.get("observedAt")
        if not isinstance(observed, (int, float)) or not 0 < observed <= time.time() + 60:
            return False
        current = self.claude_limits or {}
        if observed <= (current.get("observedAt") or 0):
            return False
        self.claude_limits = reading
        return True

    def read_claude_status(self, path: Path) -> bool:
        """Picks up plan limits the Claude Code status line wrote; True when they changed."""
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        if mtime == self._status_mtime:
            return False
        try:
            with open(path, encoding="utf-8") as fh:
                status = json.load(fh)
        except (OSError, ValueError):
            return False
        if not isinstance(status, dict):
            return False
        self._status_mtime = mtime
        if mtime < self._account_changed_at:
            return False

        def window(key, minutes):
            w = status.get(key) if isinstance(status.get(key), dict) else {}
            return limit_window(w.get("usedPercentage"), minutes, w.get("resetsAt"))

        return self.update_limits(limits_record("statusline", status.get("observedAt"),
                                                [window("fiveHour", 300), window("sevenDay", 10080)]))

    @staticmethod
    def _add(events: dict[tuple, Event], key: tuple, event: Event) -> None:
        known = events.get(key)
        if known is None:
            events[key] = event
        else:
            known.absorb(event)

    def claude_line(self, path: str, line: bytes) -> bool:
        if b'"usage"' not in line or b'"assistant"' not in line:
            return False
        try:
            r = json.loads(line)
        except ValueError:
            return False
        m = r.get("message") if r.get("type") == "assistant" else None
        u = m.get("usage") if isinstance(m, dict) else None
        if not isinstance(u, dict):
            return False
        model = m.get("model") or "unknown"
        ts = parse_ts(r.get("timestamp"))
        if model.startswith("<") or ts is None:     # "<synthetic>" placeholders carry no real usage
            return False
        details = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) else {}
        event = Event(
            ts, model, r.get("sessionId") or "", project_name(r.get("cwd")),
            input=as_int(u.get("input_tokens")),
            output=as_int(u.get("output_tokens")),
            cache_write=as_int(u.get("cache_creation_input_tokens")),
            cache_read=as_int(u.get("cache_read_input_tokens")),
            reasoning=as_int(details.get("thinking_tokens")),
        )
        self._add(self.claude, (m.get("id") or r.get("uuid") or path, r.get("requestId")), event)
        return True

    def codex_line(self, path: str, line: bytes) -> bool:
        if not any(tag in line for tag in (b"token_usage_record", b"token_count", b"session_meta", b"turn_context")):
            return False
        try:
            r = json.loads(line)
        except ValueError:
            return False
        kind = r.get("type")
        p = r.get("payload") if isinstance(r.get("payload"), dict) else {}
        f = self.codex_files[path]
        ts = parse_ts(r.get("timestamp"))
        if kind == "session_meta":
            f.project = project_name(p.get("cwd"))
            f.session = p.get("id") or p.get("session_id") or ""
            return False
        if kind == "turn_context":
            if isinstance(p.get("model"), str):
                f.model = p["model"]
            return False
        if ts is None:
            return False
        if kind == "token_usage_record" and isinstance(p.get("usage"), dict):
            if not f.has_records:
                f.has_records = True
                f.fallback.clear()
            key = (p.get("response_id") or f"{path}:{r.get('ordinal')}",)
            self._add(self.codex, key, self._codex_event(ts, p.get("model") or f.model, p.get("session_id") or f.session, f.project, p["usage"]))
            return True
        if kind == "event_msg" and p.get("type") == "token_count":
            changed = self._codex_limits(ts, p.get("rate_limits"))
            total = (p.get("info") or {}).get("total_token_usage")
            if isinstance(total, dict):
                previous, f.last_total = f.last_total, total
                if not f.has_records:
                    delta = {k: as_int(total.get(k)) - as_int((previous or {}).get(k)) for k in total}
                    if as_int(delta.get("total_tokens")) > 0:
                        key = (path, ts, as_int(total.get("total_tokens")))
                        f.fallback[key] = self._codex_event(ts, f.model, f.session, f.project, delta)
                        changed = True
            return changed
        return False

    @staticmethod
    def _codex_event(ts: float, model: str, session: str, project: str, u: dict) -> Event:
        # OpenAI counts cached tokens inside input_tokens and reasoning inside output_tokens.
        cached = as_int(u.get("cached_input_tokens"))
        written = as_int(u.get("cache_write_input_tokens"))
        return Event(
            ts, model or "unknown", session, project,
            input=max(0, as_int(u.get("input_tokens")) - cached - written),
            output=as_int(u.get("output_tokens")),
            cache_write=written,
            cache_read=cached,
            reasoning=as_int(u.get("reasoning_output_tokens")),
        )

    def _codex_limits(self, ts: float, limits) -> bool:
        if not isinstance(limits, dict) or (self.codex_limits and self.codex_limits["observedAt"] > ts):
            return False
        windows = [limit_window(w.get("used_percent"), w.get("window_minutes"), w.get("resets_at"))
                   for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict)]
        self.codex_limits = limits_record("log", ts, windows, plan=limits.get("plan_type"))
        return True

    def codex_events(self) -> list[Event]:
        events = list(self.codex.values())
        for f in self.codex_files.values():
            if not f.has_records:
                events.extend(f.fallback.values())
        return events

    def prune(self, now: float) -> None:
        cutoff = now - HISTORY_DAYS * 86400
        for events in [self.claude, self.codex] + [f.fallback for f in self.codex_files.values()]:
            for key in [k for k, e in events.items() if e.ts < cutoff]:
                del events[key]


def find_codex(configured: str | None = None) -> str | None:
    """The native codex executable: agent.json "codex", the npm install, the VS Code extension, PATH."""
    candidates = [configured] if configured else []
    if os.environ.get("APPDATA"):
        candidates.append(os.path.join(os.environ["APPDATA"], "npm", "node_modules", "@openai", "codex", "node_modules",
                                       "@openai", "codex-win32-x64", "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe"))
    candidates += sorted(glob.glob(os.path.join(os.path.expanduser("~"), ".vscode", "extensions",
                                                "openai.chatgpt-*", "bin", "*", "codex.exe")), reverse=True)
    on_path = shutil.which("codex")
    if on_path and (os.name != "nt" or on_path.lower().endswith(".exe")):
        candidates.append(on_path)
    return next((c for c in candidates if c and os.path.isfile(c)), None)


class CodexLimitReader(threading.Thread):
    """Keeps the official `codex app-server` running and reads the account's limits from it.

    The Codex desktop app polls the same request. Unlike the session logs, it shows a reset
    (including one from a reset credit) right away instead of after the next Codex turn.
    """

    TIMEOUT = 30.0

    def __init__(self, command: list[str], interval: float = CODEX_LIMIT_SECONDS) -> None:
        super().__init__(name="codex-limits", daemon=True)
        self.command = command                 # normally [codex, "app-server"]
        self.interval = interval
        self.latest: dict | None = None
        self.changes = 0                       # bumped whenever the limits change
        self._first = threading.Event()
        self._ids = 0

    def wait_first(self, timeout: float) -> bool:
        return self._first.wait(timeout)

    def run(self) -> None:
        delay = 5.0
        while True:
            started = time.time()
            try:
                self._serve()
            except Exception as err:          # noqa: BLE001 - a broken app-server must never stop the agent
                logging.warning("codex app-server: %s", err)
            delay = 5.0 if time.time() - started > 600 else min(300.0, delay * 2)
            time.sleep(delay)

    def _serve(self) -> None:
        proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        inbox: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, args=(proc.stdout, inbox), daemon=True).start()
        try:
            self._request(proc, inbox, "initialize", {"clientInfo": {"name": "token-monitor", "version": VERSION}})
            self._write(proc, {"method": "initialized"})
            while True:
                self._store(self._request(proc, inbox, "account/rateLimits/read", {"excludeResetCreditDetails": True}))
                deadline = time.time() + self.interval
                while (left := deadline - time.time()) > 0:
                    self._handle(self._receive(inbox, left))
        finally:
            proc.kill()

    @staticmethod
    def _pump(stream, inbox: queue.Queue) -> None:
        try:
            for line in stream:
                inbox.put(line)
        finally:
            inbox.put(None)                    # end of output: the app-server exited

    @staticmethod
    def _write(proc, message: dict) -> None:
        proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        proc.stdin.flush()

    @staticmethod
    def _receive(inbox: queue.Queue, timeout: float) -> dict | None:
        try:
            line = inbox.get(timeout=max(0.01, timeout))
        except queue.Empty:
            return None
        if line is None:
            raise ConnectionError("app-server exited")
        try:
            return json.loads(line)
        except ValueError:
            return None

    def _request(self, proc, inbox: queue.Queue, method: str, params: dict) -> dict:
        self._ids += 1
        rid = self._ids
        self._write(proc, {"id": rid, "method": method, "params": params})
        deadline = time.time() + self.TIMEOUT
        while (left := deadline - time.time()) > 0:
            message = self._receive(inbox, left)
            if message is None or message.get("id") != rid:
                self._handle(message)
                continue
            if "error" in message:
                raise RuntimeError(f"{method}: {message['error']}")
            return message.get("result") or {}
        raise TimeoutError(f"{method} timed out")

    def _handle(self, message: dict | None) -> None:
        if message and message.get("method") == "account/rateLimits/updated":
            self._store(message.get("params") or {})

    def _store(self, result: dict) -> None:
        snapshot = result.get("rateLimits") if isinstance(result, dict) else None
        if not isinstance(snapshot, dict):
            return
        windows = [limit_window(w.get("usedPercent"), w.get("windowDurationMins"), w.get("resetsAt"))
                   for w in (snapshot.get("primary"), snapshot.get("secondary")) if isinstance(w, dict)]
        credits = result.get("rateLimitResetCredits")
        reset_credits = credits.get("availableCount") if isinstance(credits, dict) else (self.latest or {}).get("resetCredits")
        limits = limits_record("server", time.time(), windows, plan=snapshot.get("planType"), resetCredits=reset_credits)
        same = self.latest is not None and {k: v for k, v in limits.items() if k != "observedAt"} == \
            {k: v for k, v in self.latest.items() if k != "observedAt"}
        if not same:
            self.changes += 1
            if self.latest is None:
                logging.info("Codex limits from the app-server: %s", self.command[0])
        self.latest = limits
        self._first.set()


class Tailer:
    """Reads new complete lines from every *.jsonl file under a folder."""

    def __init__(self, root: Path, handle) -> None:
        self.root = windows_long_path(root)
        self.handle = handle                 # handle(path, line) -> True if usage changed
        self.files: dict[str, list] = {}     # path -> [offset, partial line]

    def scan(self, since: float) -> None:
        if not self.root.is_dir():
            return
        for dirpath, _, names in os.walk(self.root):
            for name in names:
                if not name.endswith(".jsonl"):
                    continue
                path = os.path.join(dirpath, name)
                if path in self.files:
                    continue
                try:
                    if os.path.getmtime(path) >= since:
                        self.files[path] = [0, b""]
                except OSError:
                    pass

    def poll(self) -> bool:
        changed = False
        for path, state in list(self.files.items()):
            try:
                size = os.path.getsize(path)
            except OSError:
                del self.files[path]
                continue
            if size < state[0]:                  # rewritten: read again, keys prevent double counting
                state[0], state[1] = 0, b""
            if size == state[0]:
                continue
            try:
                with open(path, "rb") as fh:
                    fh.seek(state[0])
                    chunk = fh.read(READ_CHUNK)
            except OSError:
                continue
            state[0] += len(chunk)
            lines = (state[1] + chunk).split(b"\n")
            state[1] = lines.pop()
            for line in lines:
                if line.strip() and self.handle(path, line):
                    changed = True
        return changed

    def drain(self) -> None:
        """Read every file to its current end; bounded so an unreadable file cannot stall startup."""
        for _ in range(1000):
            self.poll()
            if not any(self._behind(path, state) for path, state in self.files.items()):
                return

    @staticmethod
    def _behind(path: str, state: list) -> bool:
        try:
            return os.path.getsize(path) > state[0]
        except OSError:
            return False


def local_midnight(now: float) -> float:
    return datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def totals(events) -> dict:
    out = {"total": 0, "input": 0, "output": 0, "cacheWrite": 0, "cacheRead": 0, "reasoning": 0, "responses": 0}
    for e in events:
        out["total"] += e.total
        out["input"] += e.input
        out["output"] += e.output
        out["cacheWrite"] += e.cache_write
        out["cacheRead"] += e.cache_read
        out["reasoning"] += e.reasoning
        out["responses"] += 1
    return out


def current_block(events: list[Event], now: float) -> dict | None:
    """The 5-hour block that contains now: it starts at the hour of the first response after a gap."""
    start = end = last = None
    members: list[Event] = []
    for e in events:
        if start is None or e.ts >= end or e.ts - last >= BLOCK_SECONDS:
            start = e.ts - e.ts % 3600
            end = start + BLOCK_SECONDS
            members = []
        members.append(e)
        last = e.ts
    if start is None or now >= end:
        return None
    return {"start": start, "end": end, **totals(members)}


def summarize(events: list[Event], now: float, with_block: bool) -> dict:
    events = sorted(events, key=lambda e: e.ts)
    midnight = local_midnight(now)
    today = [e for e in events if e.ts >= midnight]

    by_model: dict[str, int] = defaultdict(int)
    for e in today:
        by_model[e.model] += e.total
    models = [{"name": k, "total": v} for k, v in sorted(by_model.items(), key=lambda kv: -kv[1])]

    series_end = now - now % 60
    series_start = series_end - (SERIES_MINUTES - 1) * 60
    series = [0] * SERIES_MINUTES
    for e in events:
        if e.ts >= series_start:
            series[min(SERIES_MINUTES - 1, int((e.ts - series_start) // 60))] += e.total

    week = []
    for back in range(6, -1, -1):
        day_start = datetime.fromtimestamp(midnight - back * 86400 + 3600).replace(hour=0, minute=0, second=0).timestamp()
        day_end = day_start + 86400
        week.append({"day": datetime.fromtimestamp(day_start).strftime("%Y-%m-%d"),
                     "total": sum(e.total for e in events if day_start <= e.ts < day_end)})

    sessions: dict[str, Event] = {}
    for e in events:
        if now - e.ts <= ACTIVE_SECONDS:
            sessions[e.session or e.project] = e
    # The Front only counts active sessions. Project paths and names stay on the PC.
    active = [{"model": e.model, "lastAt": e.ts} for e in sorted(sessions.values(), key=lambda e: -e.ts)]

    recent = sum(e.total for e in events if now - e.ts <= 600)
    return {
        "today": totals(today),
        "models": models,
        "series": series,
        "seriesEnd": series_end,
        "week": week,
        "burnPerMin": round(recent / 10),
        "active": active,
        "lastAt": events[-1].ts if events else None,
        "lastModel": events[-1].model if events else None,
        "block": current_block(events, now) if with_block else None,
    }


def build_snapshot(store: Store, now: float, host: str, codex_server: dict | None = None) -> dict:
    offset = datetime.fromtimestamp(now).astimezone().utcoffset()
    claude = summarize(list(store.claude.values()), now, with_block=True)
    claude["limits"] = {**store.claude_limits, "plan": store.claude_plan} if store.claude_limits else None
    codex = summarize(store.codex_events(), now, with_block=False)
    # The app-server reading is normally the fresher one; a Codex turn in between can be newer still.
    codex["limits"] = max((x for x in (codex_server, store.codex_limits) if x),
                          key=lambda x: x.get("observedAt") or 0, default=None)
    return {
        "v": 1,
        "agent": VERSION,
        "host": host,
        "sentAt": now,
        "tzOffsetMin": int(offset.total_seconds() // 60) if offset else 0,
        "claude": claude,
        "codex": codex,
    }


class Pusher:
    def __init__(self, front: str, credentials: str) -> None:
        scheme, _, target = front.partition("://")
        host, _, port = target.partition(":")
        if scheme != "tls" or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError("TLS endpoint required")
        self.host, self.port = pairing.secure.address(host), int(port)
        self.url = front
        self.link = pairing.paired_link(credentials)
        self.healthy: bool | None = None

    def push(self, snapshot: dict) -> bool:
        try:
            result = self.link.request(self.host, self.port, {"type": "snapshot", "data": snapshot},
                                       PUSH_TIMEOUT_SECONDS)
            ok, reason = result.get("status") == "accepted", "snapshot rejected"
        except (OSError, ValueError) as err:
            ok, reason = False, str(err)
        if ok != self.healthy:
            if ok:
                logging.info("Front reachable: %s", self.url)
            else:
                logging.warning("Front unreachable (%s): %s", reason, self.url)
            self.healthy = ok
        return ok


def find_front(config: Path, credentials: str, url: str) -> None:
    """Runs in the background after pushes kept failing; the config reload picks up a new address."""
    moved = pairing.relocate(config, credentials, url)
    if moved:
        logging.info("Front found at a new address: %s", moved)


def config_stamp(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def load_config(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    if not cfg.get("front") or not cfg.get("credentials"):
        raise ValueError(f"{path} needs mutual TLS pairing")
    return cfg


def setup_logging(to_file: bool) -> None:
    handlers: list[logging.Handler] = []
    if to_file:
        data_dir().mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(data_dir() / "agent.log", maxBytes=1 << 20, backupCount=1, encoding="utf-8"))
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=data_dir() / "agent.json")
    parser.add_argument("--once", action="store_true", help="read the logs, push one snapshot and exit")
    parser.add_argument("--print", action="store_true", help="print the snapshot instead of pushing it")
    args = parser.parse_args(argv)
    setup_logging(to_file=not (args.once or args.print))

    if not args.once and not args.print:
        guard = socket.socket()
        try:
            guard.bind(("127.0.0.1", LOCK_PORT))
        except OSError:
            logging.info("Another agent is already running.")
            return 0

    cfg = {} if args.print else load_config(args.config)
    host = ""   # No host label in telemetry.
    pusher = None if args.print else Pusher(cfg["front"], cfg["credentials"])

    reader = None
    codex_exe = None if cfg.get("codexLimits") is False else find_codex(cfg.get("codex"))
    if codex_exe:
        reader = CodexLimitReader([codex_exe, "app-server"])
        reader.start()
        if args.print or args.once:
            reader.wait_first(20)
    else:
        logging.info("No codex executable found; Codex limits come from the session logs only.")

    def snapshot() -> dict:
        return build_snapshot(store, time.time(), host, reader.latest if reader else None)

    store = Store()
    claude_refresh = ClaudeRefresh() if not (args.once or args.print) else None
    tailers = [Tailer(claude_root(), store.claude_line), Tailer(codex_root(), store.codex_line)]
    since = time.time() - HISTORY_DAYS * 86400
    for t in tailers:
        t.scan(since)
        t.drain()
    logging.info("Token Monitor agent %s: %d log files, pushing to %s",
                 VERSION, sum(len(t.files) for t in tailers), pusher.url if pusher else "stdout")

    pending = True
    last_push = last_scan = last_prune = 0.0
    retry_at = 0.0
    failures = 0
    failing_since = None
    last_search = 0.0
    finder = None
    codex_changes = 0
    config_mtime = config_stamp(args.config)
    while True:
        now = time.time()
        if now - last_scan >= SCAN_SECONDS:
            for t in tailers:
                t.scan(since=now - 3600)     # new sessions start with a fresh file
            last_scan = now
            pending = store.read_claude_plan(claude_config_file()) or pending
            stamp = config_stamp(args.config)
            if pusher and stamp != config_mtime:   # re-paired, deployed again, or the Front found at a new address
                config_mtime = stamp
                try:
                    cfg = load_config(args.config)
                    pusher = Pusher(cfg["front"], cfg["credentials"])
                    pending, retry_at, failing_since = True, 0.0, None
                    logging.info("Config reloaded, pushing to %s", pusher.url)
                except (OSError, ValueError, TypeError, KeyError):
                    logging.error("Secure configuration unavailable. Stopping the previous connection.")
                    return 1
        for t in tailers:
            pending = t.poll() or pending
        pending = store.read_claude_status(claude_status_file()) or pending
        if claude_refresh:
            claude_refresh.maybe_start(now, store, cfg)
        if reader and reader.changes != codex_changes:
            codex_changes, pending = reader.changes, True
        if now - last_prune >= 60:
            store.prune(now)
            last_prune = now

        if args.print:
            json.dump(snapshot(), sys.stdout, ensure_ascii=False, indent=1)
            print()
            return 0
        if (pending or now - last_push >= HEARTBEAT_SECONDS) and now >= retry_at:
            if pusher.push(snapshot()):
                pending, last_push, failures, failing_since = False, now, 0, None
            else:
                failures += 1
                failing_since = failing_since or now
                retry_at = now + min(5, 2 ** min(failures, 4) / 2)
                if args.once:
                    return 1
            if args.once:
                return 0
        if (failing_since and cfg.get("credentials") and now - failing_since >= REDISCOVER_AFTER
                and now - last_search >= REDISCOVER_EVERY and not (finder and finder.is_alive())):
            last_search = now
            finder = threading.Thread(target=find_front, args=(args.config, cfg["credentials"], pusher.url), daemon=True)
            finder.start()
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
