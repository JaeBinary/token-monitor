"""Token Monitor for Windows, command line: setup, status, the Claude Code status line and removal.

  token-monitor-cli.exe                     set up, or show the status (console)
  token-monitor-cli.exe pair --code 123456 [--front <address>] [--statusline yes|no] [--no-autostart]
  token-monitor-cli.exe status
  token-monitor-cli.exe statusline          Claude Code status line (session JSON on stdin)
  token-monitor-cli.exe install             registers the installed program; run by the setup
  token-monitor-cli.exe uninstall [--keep-data] [--yes]

The desktop window (desktop.py) is token-monitor.exe and the background agent (token_agent.py)
token-monitor-agent.exe, in the same folder; the window uses the functions here. From source the same
commands run as python -I agent/tokenmonitor.py, and the agent runs under pythonw.
"""

from __future__ import annotations

import os
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves the script's folder off sys.path

if __name__ == "__main__" and sys.argv[1:2] == ["statusline"]:
    # Claude Code runs the status line on every update: answer before loading the rest of the program.
    import claude_statusline
    claude_statusline.main()
    sys.exit(0)

import argparse
import json
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

import claude_statusline
import front_link
import token_agent

APP_NAME = "Token Monitor"
PUBLISHER = "JaeBinary"
GUI_EXE, AGENT_EXE, CLI_EXE = "token-monitor.exe", "token-monitor-agent.exe", "token-monitor-cli.exe"
OLD_EXES = ("TokenMonitor.exe", "TokenMonitorAgent.exe")      # 1.3.0
FROZEN = getattr(sys, "frozen", False)
HERE = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "TokenMonitor"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\TokenMonitor"
LEGACY_SHORTCUT = "Token Monitor Agent.lnk"         # install-agent.ps1, source installs before 1.3
OWN_FILES = ("agent.json", "agent.log", "agent.log.1", "claude-status.json")
NO_WINDOW = 0x08000000                              # CREATE_NO_WINDOW
DETACHED = 0x00000008 | 0x00000200                  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def config_path() -> Path:
    return token_agent.data_dir() / "agent.json"


def paired_front() -> dict:
    """agent.json of the paired Front, or {} before pairing."""
    cfg = front_link.load_config(config_path())
    return cfg if cfg.get("key") else {}


def front_host(cfg: dict) -> str:
    return cfg.get("front", "").removeprefix("http://").split(":")[0]


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


# ----- programs and Windows registration

def pythonw() -> str:
    return str(Path(sys.executable).with_name("pythonw.exe"))


def agent_command() -> list[str]:
    return [str(HERE / AGENT_EXE)] if FROZEN else [pythonw(), "-I", str(HERE / "token_agent.py")]


def gui_command() -> list[str]:
    return [str(HERE / GUI_EXE)] if FROZEN else [pythonw(), "-I", str(HERE / "desktop.py")]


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
        for name, value in (("DisplayName", APP_NAME), ("DisplayVersion", token_agent.VERSION),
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


def agent_running() -> bool:
    """The agent holds a loopback port as its single-instance guard."""
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", token_agent.LOCK_PORT))
        except OSError:
            return True
    return False


def stop_agent() -> None:
    for name in (AGENT_EXE, OLD_EXES[1]):
        subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True, creationflags=NO_WINDOW)
    # An agent started from source (pythonw agent/token_agent.py).
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                    "Where-Object { $_.CommandLine -like '*token_agent.py*' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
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
        with open(token_agent.data_dir() / "agent.log", encoding="utf-8", errors="replace") as fh:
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
    return f'"{Path(sys.executable).as_posix()}" -I "{(HERE / "claude_statusline.py").as_posix()}"'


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
    """"none", "ours" (this program, its 1.3 name, or claude_statusline.py) or "other"."""
    current = settings.get("statusLine")
    if not current:
        return "none"
    command = current.get("command", "") if isinstance(current, dict) else ""
    ours = ("claude_statusline.py", "token-monitor", "TokenMonitor")
    return "ours" if any(mark in command for mark in ours) else "other"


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
    front_link.write_config(path, settings)


def refresh_statusline() -> None:
    """Keeps a status line that is already ours pointing at this copy of the program."""
    if current_statusline() == "ours":
        apply_statusline(True)


# ----- pairing, installation, removal (shared with the desktop window)

def finish_pairing(front: dict, key: str, autostart: bool = True) -> None:
    front_link.save_pairing(config_path(), front, key)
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
            register_startup()                      # the entry may still name the 1.3 program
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
        data = token_agent.data_dir()
        for name in OWN_FILES:                      # only our files: the folder can hold other things
            (data / name).unlink(missing_ok=True)
        try:
            data.rmdir()
        except OSError:
            pass


def schedule_folder_removal(keep_data: bool) -> None:
    """A running program cannot delete itself: cmd removes the folder once this process has exited. A status
    line run already under way may still rewrite claude-status.json, so that goes then as well."""
    if not FROZEN:
        return
    data = token_agent.data_dir()
    tail = "" if keep_data else f' & del /q "{data / "claude-status.json"}" & rmdir "{data}"'
    subprocess.Popen(f'cmd /c ping -n 3 127.0.0.1 >nul & rmdir /s /q "{HERE}"{tail}',
                     creationflags=DETACHED | NO_WINDOW, close_fds=True)


# ----- console flow

def choose_front(interactive: bool) -> dict | None:
    while True:
        print("같은 Wi-Fi에서 Front를 찾는 중입니다...")
        fronts = front_link.discover()
        for i, front in enumerate(fronts, 1):
            state = "연결 코드 표시 중" if front.get("pairing") else "PC와 연결됨" if front.get("paired") else ""
            print(f"  {i}) {front.get('name') or 'Front'}  {front['host']}  {state}")
        if len(fronts) == 1:
            return fronts[0]
        if not interactive:
            print("Front가 여러 대입니다. --front 로 주소를 지정하세요." if fronts else "Front를 찾지 못했습니다.")
            return None
        if fronts:
            pick = ask("연결할 Front의 번호를 입력하세요: ")
            if pick.isdigit() and 1 <= int(pick) <= len(fronts):
                return fronts[int(pick) - 1]
            continue
        print("Front를 찾지 못했습니다. Front에서 앱이 켜져 있고 이 PC와 같은 Wi-Fi에 있는지 확인하세요.")
        answer = ask("다시 찾으려면 Enter, 주소를 직접 입력하려면 IP, 끝내려면 q: ")
        if answer.lower() == "q":
            return None
        if answer:
            found = front_link.hello(answer)
            if found:
                return found
            print(f"{answer}에서 Front가 응답하지 않습니다.")


def offer_statusline(answer: str | None, interactive: bool) -> None:
    state = current_statusline()
    if state == "unknown":
        print("Claude Code 설정을 읽지 못해 상태줄 설정은 건너뜁니다.")
        return
    if answer is None:
        if state == "ours":
            apply_statusline(True)
            return
        if not interactive:
            return
        note = "" if state == "none" else " 지금 쓰고 있는 상태줄 설정은 바뀝니다."
        answer = ask("Claude Code 한도를 표시하려면 Claude Code 상태줄을 Token Monitor로 설정해야 합니다."
                     f"{note} 설정할까요? [Y/n] ")
    if answer.lower() in ("", "y", "yes"):
        apply_statusline(True)
        print("Claude Code 상태줄을 설정했습니다. 다음 Claude Code 응답부터 Claude 한도가 표시됩니다.")
    else:
        print("상태줄은 설정하지 않았습니다. Claude 카드에는 토큰만 표시됩니다.")


def setup(code: str | None, address: str | None, statusline: str | None, interactive: bool,
          autostart: bool = True) -> int:
    front = front_link.hello(address) if address else choose_front(interactive)
    if not front:
        if address:
            print(f"{address}에서 Front가 응답하지 않습니다.")
        return 1
    print(f"{front.get('name') or 'Front'} ({front['host']})에 연결합니다.")
    for _ in range(5):
        if not code and interactive:
            code = ask("Front 화면에 표시된 6자리 코드를 입력하세요: ")
        if not code:
            return 1
        try:
            key = front_link.pair(front["host"], code)
            break
        except front_link.PairError as err:
            print(err)
            if not interactive:
                return 1
            code = None
    else:
        return 1
    finish_pairing(front, key, autostart)
    print("Front와 연결했습니다. 에이전트가 백그라운드에서 실행됩니다.")
    offer_statusline(statusline, interactive)
    print("설정을 마쳤습니다. Front 화면에 곧 사용량이 표시됩니다.")
    return 0


def show_status() -> dict:
    cfg = paired_front()
    if not cfg:
        print("아직 Front와 연결되지 않았습니다.")
        return cfg
    host = front_host(cfg)
    reply = front_link.hello(host) if host else None
    print(f"Front: {cfg.get('frontName') or '이름 없음'} ({host}) - " + ("응답함" if reply else "응답 없음"))
    print("에이전트: " + ("실행 중" if agent_running() else "꺼져 있음"))
    labels = {"ours": "Token Monitor", "none": "설정 안 됨", "other": "다른 프로그램"}
    print("Claude Code 상태줄: " + labels.get(current_statusline(), "확인 불가"))
    return cfg


def uninstall(keep_data: bool, confirm: bool) -> int:
    if confirm and ask("Token Monitor를 이 PC에서 제거할까요? [y/N] ").lower() not in ("y", "yes"):
        return 0
    remove_installation(keep_data)
    schedule_folder_removal(keep_data)
    print("제거했습니다. Front의 앱은 Front에서 직접 삭제하세요.")
    return 0


def interactive() -> int:
    print(f"{APP_NAME} {token_agent.VERSION}\n")
    if not paired_front():
        return setup(None, None, None, interactive=True)
    show_status()
    legacy = (startup_folder() / LEGACY_SHORTCUT).exists()
    if legacy or startup_registered():
        register_startup()                          # keeps the sign-in entry pointing at this copy
    if legacy or not agent_running():
        restart_agent()
        print("에이전트를 시작했습니다.")
    refresh_statusline()
    choice = ask("\n[1] Front 다시 연결   [2] 제거   [Enter] 닫기: ")
    if choice == "1":
        return setup(None, None, None, interactive=True)
    if choice == "2":
        return uninstall(keep_data=False, confirm=True)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="token-monitor-cli", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command")
    p = commands.add_parser("pair", help="pair without prompts")
    p.add_argument("--code", required=True)
    p.add_argument("--front", help="the Front's address; searched on the local network if omitted")
    p.add_argument("--statusline", choices=("yes", "no"))
    p.add_argument("--no-autostart", action="store_true", help="do not start the agent at Windows sign-in")
    commands.add_parser("status")
    commands.add_parser("statusline", help="Claude Code status line")
    commands.add_parser("install", help="register the installed program (run by the setup)")
    u = commands.add_parser("uninstall")
    u.add_argument("--keep-data", action="store_true")
    u.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)

    if args.command == "statusline":
        claude_statusline.main()
        return 0
    try:
        if args.command == "pair":
            return setup(args.code, args.front, args.statusline, interactive=False, autostart=not args.no_autostart)
        if args.command == "status":
            show_status()
            return 0
        if args.command == "install":
            install()
            return 0
        if args.command == "uninstall":
            return uninstall(args.keep_data, confirm=not args.yes)
        result = interactive()
        ask("\nEnter를 누르면 창을 닫습니다.")
        return result
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
