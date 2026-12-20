"""Claude Code status line that also hands plan limits to the Token Monitor agent.

Claude Code pipes session JSON to this script on stdin. For claude.ai Pro/Max/Ultra
sessions it carries rate_limits.five_hour / seven_day (used_percentage, resets_at).
The script saves those to %LOCALAPPDATA%\\TokenMonitor\\claude-status.json and prints
one short status line.
"""

import json
import os
import sys
import time
from pathlib import Path


def window(value):
    if not isinstance(value, dict) or value.get("resets_at") is None:
        return None
    return {"usedPercentage": value.get("used_percentage"), "resetsAt": value.get("resets_at")}


def main() -> None:
    # Claude Code speaks UTF-8; on Windows, Python's pipe encoding would otherwise be the ANSI code page.
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        data = json.load(sys.stdin.buffer)
    except ValueError:
        return
    limits = data.get("rate_limits") if isinstance(data.get("rate_limits"), dict) else {}
    record = {
        "observedAt": time.time(),
        "version": data.get("version"),
        "fiveHour": window(limits.get("five_hour")),
        "sevenDay": window(limits.get("seven_day")),
    }
    if record["fiveHour"] or record["sevenDay"]:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "TokenMonitor"
        base.mkdir(parents=True, exist_ok=True)
        staging = base / f"claude-status.{os.getpid()}.tmp"
        staging.write_text(json.dumps(record), encoding="utf-8")
        os.replace(staging, base / "claude-status.json")

    parts = [(data.get("model") or {}).get("display_name") or ""]
    for key, label in (("fiveHour", "5시간"), ("sevenDay", "주간")):
        w = record[key]
        if w and isinstance(w.get("usedPercentage"), (int, float)):
            parts.append(f"{label} {round(w['usedPercentage'])}%")
    print(" · ".join(p for p in parts if p))


if __name__ == "__main__":
    main()
