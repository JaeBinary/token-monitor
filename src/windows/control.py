"""What the window (desktop.py) and the command line (cli.py) share: Windows registration, the agent process,
the Claude Code status line setting, finishing a pairing, installation and removal.

The installed program is one folder: token-monitor.exe (window), token-monitor-agent.exe (agent.py) and
token-monitor-cli.exe (cli.py). From source the same files run under Python, the agent under pythonw.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import agent
import pairing

APP_NAME = "Token Monitor"
PUBLISHER = "JaeBinary"
GUI_EXE, AGENT_EXE, CLI_EXE = "token-monitor.exe", "token-monitor-agent.exe", "token-monitor-cli.exe"
OLD_AGENT_EXE = "TokenMonitorAgent.exe"             # 1.3.0
FROZEN = getattr(sys, "frozen", False)
HERE = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "TokenMonitor"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\TokenMonitor"
LEGACY_SHORTCUT = "Token Monitor Agent.lnk"         # source installs before 1.3
OWN_FILES = ("agent.json", "agent.log", "agent.log.1", "claude-status.json")
NO_WINDOW = 0x08000000                              # CREATE_NO_WINDOW
DETACHED = 0x00000008 | 0x00000200                  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def config_path() -> Path:
    return agent.data_dir() / "agent.json"


def paired_front() -> dict:
    """agent.json of the paired Front, or {} before pairing."""
    cfg = pairing.load_config(config_path())
    return cfg if cfg.get("credentials") and cfg.get("front", "").startswith("tls://") else {}


def front_host(cfg: dict) -> str:
    return cfg.get("front", "").removeprefix("tls://").split(":")[0]


# ----- programs and Windows registration

def pythonw() -> str:
    return str(Path(sys.executable).with_name("pythonw.exe"))


def agent_command() -> list[str]:
    if FROZEN:
        return [str(HERE / AGENT_EXE)]
    return [pythonw(), "-I", str(HERE / "agent.py"), "--config", str(config_path())]


def startup_folder() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def start_menu_shortcut() -> Path:
    return startup_folder().parent / f"{APP_NAME}.lnk"


def startup_registered() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
        return True
    except OSError:
        return False


def register_startup() -> None:
    """Starts the agent at Windows sign-in (HKCU Run) and drops the shortcut older versions used."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(agent_command()))
    (startup_folder() / LEGACY_SHORTCUT).unlink(missing_ok=True)


def unregister_startup() -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_VALUE)
    except OSError:
        pass
    (startup_folder() / LEGACY_SHORTCUT).unlink(missing_ok=True)


def register_program() -> None:
    """Start menu shortcut and the entry in Windows Settings > Apps, for the installed program."""
    import winreg
    target = HERE / GUI_EXE
    env = {**os.environ, "TM_LINK": str(start_menu_shortcut()), "TM_TARGET": str(target), "TM_DIR": str(HERE)}
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:TM_LINK); "
                    "$s.TargetPath=$env:TM_TARGET; $s.WorkingDirectory=$env:TM_DIR; "
                    "$s.IconLocation=$env:TM_TARGET+',0'; $s.Description='Token Monitor'; $s.Save()"],
                   env=env, capture_output=True, creationflags=NO_WINDOW, check=True)
    size_kb = sum(f.stat().st_size for f in HERE.rglob("*") if f.is_file()) // 1024
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
        for name, value in (("DisplayName", APP_NAME), ("DisplayVersion", agent.VERSION),
                            ("Publisher", PUBLISHER), ("DisplayIcon", f"{target},0"), ("InstallLocation", str(HERE)),
                            ("UninstallString", subprocess.list2cmdline([str(target), "--uninstall"]))):
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name, value in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", size_kb)):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)


def unregister_program() -> None:
    import winreg
    start_menu_shortcut().unlink(missing_ok=True)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass


# ----- the agent process

def agent_running() -> bool:
    """The agent holds a loopback port as its single-instance guard."""
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", agent.LOCK_PORT))
        except OSError:
            return True
    return False


def source_agent_pattern() -> str:
    """Identify our pythonw command even when the installer runs outside the checkout."""
    # Other projects also have windows/agent.py. Require our config path or the
    # specific legacy script that older versions launched without --config.
    config = re.escape(str(config_path()))
    return rf'\s-I\s+"?(?:[^"]*[\\/]windows[\\/]agent\.py"?\s+--config\s+"?{config}|[^"]*[\\/]agent[\\/]token_agent\.py)"?$'


def stop_agent() -> None:
    for name in (AGENT_EXE, OLD_AGENT_EXE):
        subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True, creationflags=NO_WINDOW)
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                    "Where-Object { $_.CommandLine -match $env:TM_AGENT_PATTERN } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   env={**os.environ, "TM_AGENT_PATTERN": source_agent_pattern()},
                   capture_output=True, creationflags=NO_WINDOW)
    for _ in range(20):
        if not agent_running():
            return
        time.sleep(0.25)


def restart_agent() -> None:
    stop_agent()
    subprocess.Popen(agent_command(), cwd=str(HERE), creationflags=DETACHED | NO_WINDOW, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def link_state() -> tuple[bool | None, str]:
    """The agent's last push outcome from agent.log (it logs changes only): (reached, "HH:MM"), or (None, "")."""
    try:
        with open(agent.data_dir() / "agent.log", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-200:]
    except OSError:
        return None, ""
    for line in reversed(lines):
        m = re.match(r"\d{4}-\d\d-\d\d (\d\d:\d\d):\d\d,\d+ \w+ Front (reachable|unreachable)", line)
        if m:
            return m.group(2) == "reachable", m.group(1)
    return None, ""


# ----- Claude Code status line (the source of the Claude plan limits)

def claude_settings_path() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "settings.json"


def statusline_command() -> str:
    if FROZEN:
        return f'"{(HERE / CLI_EXE).as_posix()}" statusline'
    return f'"{Path(sys.executable).as_posix()}" -I "{(HERE / "cli.py").as_posix()}" statusline'


def read_settings(path: Path) -> dict:
    """Claude Code's settings; raises rather than returning {} so a broken file is never overwritten."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def statusline_state(settings: dict) -> str:
    """"none", "ours" (this program, a source checkout, or an older version) or "other"."""
    current = settings.get("statusLine")
    if not current:
        return "none"
    command = current.get("command", "") if isinstance(current, dict) else ""
    if not isinstance(command, str):
        return "other"
    command = command.strip().replace("\\", "/").casefold()
    if command == statusline_command().casefold():
        return "ours"
    # Recognize installed and legacy commands without claiming unrelated cli.py scripts.
    if re.search(r'(?:^|[/ "])(?:token-monitor-cli\.exe|tokenmonitor\.exe|token-monitor/(?:src/)?windows/cli\.py)'
                 r'"?\s+statusline$', command):
        return "ours"
    return "ours" if re.search(r'(?:^|[/ "])claude_statusline\.py"?$', command) else "other"


def current_statusline() -> str:
    try:
        return statusline_state(read_settings(claude_settings_path()))
    except (OSError, ValueError):
        return "unknown"


def apply_statusline(enable: bool) -> None:
    """Points the status line at this program, or removes it if it is ours. Backs the file up first."""
    path = claude_settings_path()
    settings = read_settings(path)
    if enable:
        settings["statusLine"] = {"type": "command", "command": statusline_command()}
    elif statusline_state(settings) == "ours":
        del settings["statusLine"]
    else:
        return
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".tokenmonitor.bak"))
    pairing.write_config(path, settings)


def refresh_statusline() -> None:
    """Keeps a status line that is already ours pointing at this copy of the program."""
    if current_statusline() == "ours" and read_settings(claude_settings_path()).get("statusLine", {}).get("command") != statusline_command():
        apply_statusline(True)


# ----- pairing, installation, removal

def finish_pairing(front: dict, credentials: str, autostart: bool = True) -> None:
    verified = pairing.hello(front["host"], timeout=5, credentials=credentials)
    if verified:
        front = verified
    pairing.save_pairing(config_path(), front, credentials)
    if autostart:
        register_startup()
    else:
        unregister_startup()
    restart_agent()


def install() -> None:
    """After the setup unpacked a new version: register it and restart the agent if a Front is paired."""
    register_program()
    if paired_front():
        if startup_registered():
            register_startup()                      # the entry may still name an older program
        refresh_statusline()
        restart_agent()


def remove_installation(keep_data: bool) -> None:
    unregister_startup()
    unregister_program()
    stop_agent()
    try:
        apply_statusline(False)
    except (OSError, ValueError):
        pass                                        # a broken settings.json is left alone
    if not keep_data:
        data = agent.data_dir()
        for name in OWN_FILES:                      # only our files: the folder can hold other things
            (data / name).unlink(missing_ok=True)
        try:
            data.rmdir()
        except OSError:
            pass


def removal_command(keep_data: bool) -> str:
    """Deletes this program's own files, then the folder only if nothing else is left in it (rmdir without /s):
    never the whole folder, which could be one the files were unpacked into. A status line run already under
    way may still rewrite claude-status.json, so that goes as well."""
    programs = " ".join(f'"{HERE / name}"' for name in (GUI_EXE, AGENT_EXE, CLI_EXE))
    steps = [f'rmdir /s /q "{HERE / "_internal"}"', f"del /q {programs}", f'rmdir "{HERE}"']
    if not keep_data:
        data = agent.data_dir()
        steps += [f'del /q "{data / "claude-status.json"}"', f'rmdir "{data}"']
    return "cmd /c ping -n 3 127.0.0.1 >nul & " + " & ".join(steps)


def schedule_folder_removal(keep_data: bool) -> None:
    """A running program cannot delete itself: cmd removes its files once this process has exited."""
    if FROZEN:
        subprocess.Popen(removal_command(keep_data), creationflags=DETACHED | NO_WINDOW, close_fds=True)
