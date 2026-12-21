"""Token Monitor command line (token-monitor-cli.exe): the Claude Code status line, setup, status and removal.

  token-monitor-cli.exe                     set up, or show the status (console)
  token-monitor-cli.exe pair --code 123456 [--front <address>] [--statusline yes|no] [--no-autostart]
  token-monitor-cli.exe status
  token-monitor-cli.exe statusline          Claude Code status line (session JSON on stdin)
  token-monitor-cli.exe install             registers the installed program; run by the setup
  token-monitor-cli.exe uninstall [--keep-data] [--yes]

From source: python -I src/windows/cli.py <command>.
"""

from __future__ import annotations

import os
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves the script's folder off sys.path

if __name__ == "__main__" and sys.argv[1:2] == ["statusline"]:
    # Claude Code runs the status line on every update: answer before loading the rest of the program.
    import statusline
    statusline.main()
    sys.exit(0)

import argparse  # noqa: E402

import agent  # noqa: E402
import control  # noqa: E402
import pairing  # noqa: E402
import statusline  # noqa: E402


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def choose_front(interactive: bool) -> dict | None:
    while True:
        print("같은 Wi-Fi에서 Front를 찾는 중입니다...")
        fronts = pairing.discover()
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
            found = pairing.hello(answer)
            if found:
                return found
            print(f"{answer}에서 Front가 응답하지 않습니다.")


def offer_statusline(answer: str | None, interactive: bool) -> None:
    state = control.current_statusline()
    if state == "unknown":
        print("Claude Code 설정을 읽지 못해 상태줄 설정은 건너뜁니다.")
        return
    if answer is None:
        if state == "ours":
            control.apply_statusline(True)
            return
        if not interactive:
            return
        note = "" if state == "none" else " 지금 쓰고 있는 상태줄 설정은 바뀝니다."
        answer = ask("Claude Code 한도를 표시하려면 Claude Code 상태줄을 Token Monitor로 설정해야 합니다."
                     f"{note} 설정할까요? [Y/n] ")
    if answer.lower() in ("", "y", "yes"):
        control.apply_statusline(True)
        print("Claude Code 상태줄을 설정했습니다. 다음 Claude Code 응답부터 Claude 한도가 표시됩니다.")
    else:
        print("상태줄은 설정하지 않았습니다. Claude 카드에는 토큰만 표시됩니다.")


def setup(code: str | None, address: str | None, statusline_answer: str | None, interactive: bool,
          autostart: bool = True) -> int:
    front = pairing.hello(address) if address else choose_front(interactive)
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
            def confirm(check):
                print(f"Front와 PC에서 인증번호가 모두 일치할 때만 양쪽에서 승인하세요.\n{check}")
                return ask("인증번호가 일치합니까? [y/N] ").lower() in ("y", "yes")
            key = pairing.pair(front["host"], code, confirm=confirm)
            break
        except pairing.PairError as err:
            print(err)
            if not interactive:
                return 1
            code = None
    else:
        return 1
    control.finish_pairing(front, key, autostart)
    print("Front와 연결했습니다. 에이전트가 백그라운드에서 실행됩니다.")
    offer_statusline(statusline_answer, interactive)
    print("설정을 마쳤습니다. Front 화면에 곧 사용량이 표시됩니다.")
    return 0


def show_status() -> dict:
    cfg = control.paired_front()
    if not cfg:
        print("아직 Front와 연결되지 않았습니다.")
        return cfg
    host = control.front_host(cfg)
    reply = pairing.hello(host, credentials=cfg["credentials"]) if host else None
    print(f"Front: {cfg.get('frontName') or '이름 없음'} ({host}) - " + ("응답함" if reply else "응답 없음"))
    print("에이전트: " + ("실행 중" if control.agent_running() else "꺼져 있음"))
    labels = {"ours": "Token Monitor", "none": "설정 안 됨", "other": "다른 프로그램"}
    print("Claude Code 상태줄: " + labels.get(control.current_statusline(), "확인 불가"))
    return cfg


def uninstall(keep_data: bool, confirm: bool) -> int:
    if confirm and ask("Token Monitor를 이 PC에서 제거할까요? [y/N] ").lower() not in ("y", "yes"):
        return 0
    control.remove_installation(keep_data)
    control.schedule_folder_removal(keep_data)
    print("제거했습니다. Front의 앱은 Front에서 직접 삭제하세요.")
    return 0


def interactive() -> int:
    print(f"{control.APP_NAME} {agent.VERSION}\n")
    if not control.paired_front():
        return setup(None, None, None, interactive=True)
    show_status()
    legacy = (control.startup_folder() / control.LEGACY_SHORTCUT).exists()
    if legacy or control.startup_registered():
        control.register_startup()                  # keeps the sign-in entry pointing at this copy
    if legacy or not control.agent_running():
        control.restart_agent()
        print("에이전트를 시작했습니다.")
    control.refresh_statusline()
    choice = ask("\n[1] Front 다시 연결   [2] 제거   [Enter] 닫기: ")
    if choice == "1":
        return setup(None, None, None, interactive=True)
    if choice == "2":
        return uninstall(keep_data=False, confirm=True)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="token-monitor-cli", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command")
    p = commands.add_parser("pair", help="pair and compare the certificate code on both screens")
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
        statusline.main()
        return 0
    try:
        if args.command == "pair":
            return setup(args.code, args.front, args.statusline, interactive=False, autostart=not args.no_autostart)
        if args.command == "status":
            show_status()
            return 0
        if args.command == "install":
            control.install()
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
