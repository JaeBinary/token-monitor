# Token Monitor

토스 프론트(Toss Front)에 이 PC의 Claude Code와 ChatGPT Codex 사용량을 실시간으로 표시합니다. 한도가 언제 초기화되는지와 지금 얼마나 남았는지를 보고 사용 속도를 나눠 쓰기 위한 화면입니다.

```
Windows PC                                         Toss Front (Android 11)
token-monitor-agent.exe ── HTTP POST, 접속 키 ──▶ com.jaebinary.tokenmonitor (홈 앱)
  ~/.claude/projects/**/*.jsonl                      :9000/v1/snapshot → WebView 대시보드
  ~/.codex/sessions/**/*.jsonl
```

- PC 에이전트는 두 도구의 로그를 1초마다 따라 읽습니다. 새 응답이 기록되면 바로, 변화가 없으면 10초마다 스냅샷을 보냅니다.
- Front 앱이 서버 역할을 합니다. PC는 밖으로 나가는 연결만 하므로 Windows 방화벽을 바꿀 필요가 없습니다.
- Front 화면은 [Toss Front 플러그인 템플릿](https://github.com/tossplace/toss-front-plugin-template/tree/aaa4560a4c941637ff763505a5fbbe10fcbb6d00)의 400×640 캔버스를 기기 화면에 맞춰 키웁니다. 카드와 배지, 글자 크기, 라이트·다크 색상은 Toss Design System을 참고했습니다. 글꼴은 Pretendard(OFL)입니다.

## 설치

배포본은 `dist\<버전>\`의 두 파일입니다. Python이나 adb는 필요하지 않습니다.

| 파일 | 설치 |
|---|---|
| `token-monitor.apk` | Front에 설치하고 앱을 엽니다. 화면에 6자리 연결 코드가 표시됩니다. 홈 화면으로 쓰려면 앱 메뉴의 '홈 앱 변경'에서 지정합니다. |
| `token-monitor-setup.exe` | Front와 같은 Wi-Fi에 있는 Windows PC에서 실행합니다. 설치가 끝나면 Token Monitor 창이 열립니다. |

1. 창에서 같은 Wi-Fi의 Front를 자동으로 찾습니다. 찾지 못하면 Front의 IP 주소로 찾을 수 있습니다.
2. Front 화면의 6자리 코드를 입력하고 **연결**을 누릅니다.
3. **Claude Code 상태줄 설정**을 켜 두면 Claude 한도도 표시됩니다. Claude 한도는 이 상태줄로만 받습니다. 기존 설정 파일은 `settings.json.tokenmonitor.bak`으로 백업합니다.

- 설치 위치는 `%LOCALAPPDATA%\Programs\TokenMonitor`이고 관리자 권한이 필요 없습니다. 시작 메뉴에 'Token Monitor'가, Windows 설정의 앱 목록에 제거 항목이 생깁니다. 새 버전의 설치 프로그램을 실행하면 그 자리에서 바꿉니다.
- 서명되지 않은 실행 파일이라 인터넷에서 받으면 Windows SmartScreen 경고가 나옵니다. '추가 정보 → 실행'으로 진행합니다.

## PC 프로그램

| 파일 | 역할 |
|---|---|
| `token-monitor.exe` | 창. 연결, 상태 확인, 다시 연결, 제거 |
| `token-monitor-agent.exe` | 창 없는 에이전트. Windows 로그인 시 자동 실행(HKCU Run). 창을 닫아도 계속 실행 |
| `token-monitor-cli.exe` | 명령줄. Claude Code 상태줄과 아래 명령 |

창은 제목과 상태, 창 버튼을 한 줄에 둔 머리글 아래에 흰 카드를 배치합니다. 머리글을 끌어 창을 옮깁니다. Windows 11에서는 모서리가 둥글게 표시됩니다.

- **연결 전**: 왼쪽에 찾은 Front 목록, 오른쪽에 코드 입력 6칸과 'Claude Code 상태줄 설정', 'Windows 로그인 시 자동 실행' 선택이 있습니다. 숫자 키, 붙여넣기, Backspace, Enter를 씁니다.
- **연결 후**: Front의 응답, 에이전트 실행과 마지막 전송 상태, Claude Code 상태줄 설정을 4초마다 확인합니다. 에이전트 다시 시작, 자동 실행 켜기·끄기, 상태줄 설정·해제, 기록 폴더 열기, 제거를 할 수 있습니다.
- 머리글의 상태는 '실시간 전송 중', 'Front 응답 없음', '전송 실패', '에이전트 꺼짐' 중 하나입니다.

```powershell
token-monitor-cli.exe status
token-monitor-cli.exe pair --code 123456 [--front 192.168.0.66] [--statusline yes|no] [--no-autostart]
token-monitor-cli.exe uninstall [--keep-data] [--yes]
```

- Front IP가 바뀌면 에이전트가 1분 뒤 같은 대역(/24)에서 Front를 기기 ID로 다시 찾아 주소를 고칩니다.
- 다른 PC로 옮기거나 다시 연결하려면 Front 메뉴의 'PC 연결 코드 보기'로 새 코드를 띄우고 창의 **다시 연결**을 누릅니다. 마지막에 연결한 PC 한 대만 보낼 수 있습니다.
- 코드는 10분 동안 유효하고, 5번 틀리면 30초 동안 막힌 뒤 새 코드로 바뀝니다.

## Front 화면

- 한도마다(Claude는 5시간·주간, Codex는 주간과 요금제에 따라 5시간):
  - 남은 양 %를 큰 숫자로, 초기화까지 남은 시간과 초기화 시각을 함께 표시
  - 막대는 남은 비율만 각 도구의 대표 색으로 표시
  - 사용 속도는 막대 아래에 '여유 있음', '적정 속도', '소진 예상' 등으로 안내. 예상 시각은 현재까지의 평균 사용 속도를 기준으로 계산
  - 한도를 모두 쓰면 '한도 소진'을 표시. 초기화 시각이 지났지만 새 한도 정보가 도착하지 않았으면 '한도 갱신 대기'를 표시
- 한도가 2개인 도구는 좌우로 나란히 배치
- 카드 아래에는 오늘 토큰, 요금제, 남은 초기화 크레딧(Codex)을 표시. 한도 정보를 받은 지 15분이 넘으면 요금제 자리에 기준 시각을 표시
- 30초 넘게 데이터가 오지 않으면 '연결 끊김'과 마지막 수신 시각을 표시하고 막대를 회색으로 변경. 새 데이터를 받으면 자동 복구
- 화면을 길게 누르거나 키보드에서 F10 또는 메뉴 키를 누르면 화면 테마, PC 연결 코드 보기·닫기, 새로고침, Android 설정, 홈 앱 변경 메뉴가 열림
- PC와 연결되지 않았거나 'PC 연결 코드 보기'를 누르면 6자리 연결 코드, 기기 이름과 주소, 유효 시각을 표시
- 화면 테마: 시스템 설정 따름(기본, Android 다크 테마와 그 예약 시간을 따름) / 라이트 / 다크
- 화면 제목과 앱 이름은 "Agentic AI 실시간 사용량"입니다.

아이콘과 대표 색:

- **앱 아이콘**: 어두운 타일 위의 막대 두 개(Claude 주황, Codex 파랑)는 남은 한도를 뜻합니다. `agent/app_icon.py`가 PC 실행 파일과 창의 아이콘을 그리고, `android/res/drawable/ic_monitor.xml`이 같은 그림입니다.
- **Claude**: Claude 데스크톱 앱 로고. 색은 로고 최빈색 `#D97553`
- **Codex**: [lobehub icons `dark/codex-color.png`](https://cdn.jsdelivr.net/npm/@lobehub/icons-static-png@latest/dark/codex-color.png)(2026-12-20 기준 2.7.0). 색은 아이콘 그라데이션에서 최빈색 `#7798FF`에 가장 가까우면서 흰 배경 대비 3:1을 넘는 `#6C89FF`

## 한도 데이터 출처

- **Claude**: Claude Code 상태줄이 받은 `rate_limits`. Claude Code가 실행 중일 때 갱신됩니다. 요금제명은 `~/.claude.json`의 계정 정보(`organizationType`, `seatTier`)에서 읽습니다. 로그인 토큰이 든 `.credentials.json`은 읽지 않습니다.
- **Codex**: 에이전트가 공식 `codex app-server`를 띄워 두고 1분마다 `account/rateLimits/read`를 요청합니다(Codex 데스크톱 앱과 같은 요청, 기존 Codex 로그인 사용). 초기화 크레딧을 쓴 경우도 바로 반영됩니다. codex 실행 파일을 못 찾으면 세션 로그 값만 씁니다.
- `%LOCALAPPDATA%\TokenMonitor\agent.json`에 `"codex": "<codex.exe 경로>"`로 실행 파일을 지정하거나, `"codexLimits": false`로 app-server 조회를 끌 수 있습니다.

## 집계 기준과 한계

- 이 PC의 로그만 셉니다. claude.ai 웹, 클라우드 세션, Codex 클라우드 작업은 포함되지 않습니다.
- 응답이 끝날 때마다 갱신됩니다. 스트리밍 중에 같은 응답이 여러 번 기록되면 항목별 최댓값으로 합칩니다.
- Claude Code 로그 형식은 공식 문서상 내부 형식이라 버전이 바뀌면 달라질 수 있습니다.
- 토큰 합계에는 캐시 읽기가 포함됩니다. 비용(USD)은 표시하지 않습니다.

## 문제 해결

- **Front 화면에 'PC 연결 필요'**: 아직 연결한 PC가 없습니다. PC에서 Token Monitor를 열고 화면의 코드를 입력합니다.
- **'연결 끊김'**: PC가 꺼졌거나 에이전트가 멈춘 상태입니다. Token Monitor 창을 열면 상태를 보여 주고, 꺼져 있던 에이전트를 시작합니다. 자세한 내용은 창의 '기록 폴더 열기'에서 `agent.log`를 봅니다.
- **Front 주소가 바뀜**: 에이전트가 1분 안에 다시 찾습니다(실패하면 5분마다 다시 시도). 다른 대역으로 옮겼다면 창에서 다시 연결합니다.
- **`agent.log`에 `Front unreachable`이 자주 남음**: Front가 같은 이름(SSID)의 2.4 GHz와 5 GHz 사이를 오가는 로밍이 주된 원인일 수 있습니다. 로밍할 때 몇 초씩 끊기고, 약 10초 뒤 기존 연결(adb 포함)이 한꺼번에 끊깁니다. `adb shell "dumpsys wifi | grep CMD_START_ROAM"`으로 확인합니다(`lastFreq`는 떠나기 전 주파수). [Wi-Fi 대역 고정](#wi-fi-대역-고정)으로 막을 수 있습니다. 짧은 패킷 손실에 대비해 에이전트는 전송마다 최대 8초를 기다리고(Windows는 연결 요청을 1·3·7초에 다시 보냄), 앱은 대시보드가 떠 있는 동안 Wi-Fi 절전을 꺼 둡니다.

## Wi-Fi 대역 고정

Front의 Wi-Fi 네트워크를 공유기 주소(BSSID) 하나에 고정해 대역 사이의 로밍을 막습니다. Front가 adb로 연결돼 있어야 합니다.

```powershell
.\pin-front-wifi.ps1                            # 현재 연결과 고정 상태 확인
.\pin-front-wifi.ps1 -Bssid aa:bb:cc:dd:ee:ff   # 고정 (주소 목록: adb shell cmd wifi list-scan-results)
.\pin-front-wifi.ps1 -Clear                     # 고정 해제
```

- `tools/WifiPin.java`를 Front에서 adb 셸 권한으로 실행해 저장된 네트워크의 BSSID 항목만 바꿉니다. 비밀번호는 그대로이고 연결도 끊기지 않습니다. Android가 설정을 저장하므로 재부팅 후에도 유지됩니다.
- 고정하면 Android는 그 주소에만 연결하고, 그 대역이 꺼져도 다른 대역으로 넘어가지 않습니다. 공유기를 바꾸거나 초기화하기 전에 `-Clear`로 해제합니다. 이미 연결되지 않는다면 Front의 Wi-Fi 설정에서 네트워크를 삭제하고 비밀번호를 다시 입력합니다.

## 개발

Windows PowerShell에서 실행합니다. 실행 정책 때문에 막히면 `powershell -ExecutionPolicy Bypass -File .\<스크립트>.ps1`로 실행합니다.

```powershell
.\prepare-tools.ps1    # JDK 17과 Android 빌드 도구를 받아 SHA-256 검증 (약 300MB)
.\build-android.ps1    # dist\<버전>\token-monitor.apk
.\build-pc.ps1         # dist\<버전>\token-monitor-setup.exe (테스트 후 빌드)
```

- `build-pc.ps1`은 Python 3.14로 `.tools\pyinstaller`에 가상 환경을 만들고 `packaging/requirements-build.txt`의 PyInstaller와 PySide6를 해시 확인 후 설치합니다.
- `release.json`의 버전이 앱(`android/AndroidManifest.xml`)과 PC 프로그램(`agent/token_agent.py`의 `VERSION`)에 모두 같아야 빌드됩니다.
- APK 서명 키는 처음 빌드할 때 `%LOCALAPPDATA%\TokenMonitor\signing\`에 만들어집니다. 앱을 업데이트하려면 같은 키가 필요하므로 보관합니다.
- 테스트: `python -I -m unittest discover -s tests` (창 테스트는 PySide6가 있을 때만 실행)
- 소스에서 바로 실행: `python -I agent/tokenmonitor.py`(명령줄), PySide6가 있으면 `python -I agent/desktop.py`(창). 에이전트는 pythonw로 실행합니다.
- 화면 미리보기: `python -I tools/preview-ui.py [--demo]`는 Front 화면을(Edge 또는 Chrome 필요), `python -I agent/desktop.py --preview <폴더>`는 PC 창을 예시 데이터로 캡처합니다.
- adb로 개발 중인 Front에 바로 넣을 때는 `.\deploy-front.ps1`을 씁니다. 설치, 접속 키 전달, 홈 앱 지정, `agent.json` 작성을 adb로 처리합니다. 연결된 기기가 한 대이고 기기 이름이 `JBK-Front`일 때만 자동으로 진행하고, 다른 기기는 `-Device <adb 기기 식별자>`로 지정합니다. 같은 기기가 IP 주소와 mDNS 이름으로 두 번 연결돼 있으면 한 대로 봅니다.

| 위치 | 내용 |
|---|---|
| `agent/token_agent.py` | 에이전트 (표준 라이브러리만 사용) → `token-monitor-agent.exe` |
| `agent/tokenmonitor.py` | 연결·설치·제거·상태와 Claude Code 상태줄 명령 → `token-monitor-cli.exe` |
| `agent/desktop.py` | 창 (PySide6) → `token-monitor.exe` |
| `agent/front_link.py` | Front 찾기(`GET /v1/hello`), 코드로 연결(`POST /v1/pair`), 주소가 바뀐 Front 다시 찾기 |
| `agent/claude_statusline.py` | Claude Code 상태줄에서 요금제 한도(%)를 넘겨받음 |
| `agent/app_icon.py` | 앱 아이콘 |
| `packaging/` | PyInstaller 설정, 설치 프로그램(`setup_main.py`), 빌드 의존성 |
| `android/` | Front 앱 (Java, WebView, `SnapshotServer`), `android/assets/ui/`가 대시보드 |
| `brand/` | Pretendard 글꼴(OFL)과 카드 아이콘 |
| `tests/` | 단위 테스트 |
| `pin-front-wifi.ps1`, `tools/WifiPin.java` | [Wi-Fi 대역 고정](#wi-fi-대역-고정) |
| `%LOCALAPPDATA%\TokenMonitor\` | `agent.json`(Front 주소와 접속 키), `agent.log`(연결 상태가 바뀔 때만 기록) |

## 제거

1. PC: Token Monitor 창에서 **제거**를 누르거나, Windows 설정의 앱 목록에서 Token Monitor를 제거합니다. 자동 실행, 에이전트, Token Monitor가 설정한 상태줄, 연결 정보와 기록, 설치 폴더를 지웁니다. 같은 폴더의 다른 파일(개발 PC의 `signing\` 등)은 남깁니다.
2. Front: 앱 메뉴의 '홈 앱 변경'에서 다른 홈 앱을 지정한 뒤 Android 설정에서 앱을 삭제합니다.
