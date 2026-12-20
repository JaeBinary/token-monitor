# Token Monitor 사용법

[처음 설치하기](../README.md) · [개발 및 빌드](development.md)

## PC와 Front 연결

[최신 릴리스](https://github.com/JaeBinary/token-monitor/releases/latest)의 [APK](https://github.com/JaeBinary/token-monitor/releases/latest/download/token-monitor.apk)는 토스 프론트에 설치하고, [설치 EXE](https://github.com/JaeBinary/token-monitor/releases/latest/download/token-monitor-setup.exe)는 Windows PC에서 실행하세요. PC 창, 에이전트와 명령줄 프로그램이 함께 설치됩니다. Python이나 adb를 따로 설치하거나 `.ps1` 파일을 실행할 필요가 없습니다.

Front와 PC를 서로 통신할 수 있는 같은 Wi-Fi에 연결하세요. 사용량을 보려면 해당 PC에서 Claude Code 또는 Codex를 사용해야 합니다. 이 두 도구는 설치 파일에 포함되지 않습니다.

![Front를 선택하고 6자리 연결 코드를 입력하는 Windows 화면](images/connect.png)

- 연결 코드는 10분간 유효합니다. 5회 틀리면 30초 뒤 Front에 표시된 새 코드로 다시 시도하세요.
- **Claude Code 상태줄 설정**을 선택하면 기존 설정 파일을 `settings.json.tokenmonitor.bak`으로 백업한 뒤 상태줄을 변경합니다. 다른 상태줄을 쓰고 있다면 이 옵션을 해제한 채 연결할 수 있습니다.
- **Windows 로그인 시 자동 실행**을 선택하면 로그인할 때 에이전트가 시작됩니다. 시작 메뉴에서 **Token Monitor**를 열면 전송 상태를 확인할 수 있습니다.
- PC를 바꾸려면 Front 화면을 길게 눌러 **PC 연결 코드 보기**를 선택하고 새 PC에서 연결하세요. 마지막에 연결한 PC 한 대만 전송할 수 있습니다.

## 화면 읽기

Front의 숫자와 막대는 **남은 한도**입니다. 초기화까지 남은 시간 아래에는 초기화 시각과 현재 속도로 사용했을 때의 소진 예상 시각이 표시됩니다. **한도 갱신 대기**는 초기화 시각이 지났고 새 한도 정보가 아직 도착하지 않았다는 뜻입니다.

오늘의 토큰 수는 이 PC의 Claude Code와 Codex 세션 기록에서 집계하며 캐시 읽기도 포함합니다. 한도는 계정 기준입니다. 한도 정보를 받은 지 15분이 지나면 요금제명 대신 마지막 확인 시각이 표시됩니다.

화면을 길게 누르거나 F10을 눌러 **화면 테마**에서 시스템 설정, 라이트, 다크 중 하나를 선택하세요. **홈 앱 변경**에서 이 앱을 기본 홈 화면으로 지정할 수 있습니다.

## 문제 해결

| 증상 | 확인할 내용 |
| --- | --- |
| 기기 목록이 비어 있음 | Front에서 **Agentic AI 실시간 사용량**을 열고 PC에서 **다시 찾기**를 누르세요. 그래도 보이지 않으면 연결 코드 아래의 IP 주소를 PC에서 입력하세요. |
| 연결 끊김 | 30초 동안 전송을 받지 못한 상태입니다. PC에서 에이전트 실행 여부와 Wi-Fi를 확인하세요. **기록 폴더 열기**에서 `agent.log`를 확인할 수 있습니다. |
| Front 주소가 바뀜 | 코드로 연결한 기기는 전송 실패 1분 후 같은 대역에서 자동으로 다시 찾습니다. 다른 대역으로 옮겼다면 **다시 연결**을 사용하세요. |
| Claude 한도가 표시되지 않음 | PC에서 **Claude Code 상태줄**을 설정하고 Claude Code의 다음 응답을 기다리세요. |
| Codex 한도가 오래됨 | 이 PC에서 Codex에 로그인했는지 확인하세요. 실행 파일을 찾지 못할 때는 [경로를 지정](development.md#사용량-데이터)할 수 있습니다. |

## 보안과 개인정보

- Front와 PC는 같은 네트워크에서 HTTP(포트 9000)로 통신하며 **암호화하지 않습니다**. 접속 키와 사용량이 네트워크에 그대로 지나가므로 집이나 사무실처럼 신뢰할 수 있는 Wi-Fi에서만 사용하세요.
- 전송하는 내용은 토큰 수, 한도와 초기화 시각, 모델명과 요금제명입니다. 대화 내용, 코드, 프로젝트 폴더 이름, PC 이름, 로그인 토큰은 보내지 않습니다. Claude 요금제명은 `~/.claude.json`에서 읽으며 로그인 토큰이 든 `.credentials.json`은 읽지 않습니다.
- PC는 Front를 찾을 때 같은 대역(/24)의 9000번 포트에 요청합니다.
- 접속 키는 PC의 `%LOCALAPPDATA%\TokenMonitor\agent.json`과 Front 앱 저장소에만 있습니다. 연결 코드는 10분간 유효하고 5회 틀리면 30초간 막힙니다.
- 실행 파일에는 코드 서명이 없습니다. 내려받은 파일이 [릴리스](https://github.com/JaeBinary/token-monitor/releases) 설명에 적힌 SHA-256과 같은지 확인하세요(`Get-FileHash <파일>`).

## 업데이트와 제거

새 Windows 설치 파일을 실행하면 기존 설치 폴더를 교체합니다. 같은 서명 키로 빌드한 APK를 Front에 설치하면 앱을 업데이트할 수 있습니다.

- **Windows**에서는 Token Monitor 창의 **제거** 또는 설정의 앱 목록을 이용하세요. 자동 실행, 이 앱이 설정한 상태줄, 연결 정보와 로그가 삭제됩니다. 이전 상태줄이 필요하면 백업에서 해당 설정을 복원하세요.
- **Front**에서 기본 홈 앱으로 쓰고 있다면 **홈 앱 변경**으로 다른 앱을 지정한 뒤 Android 설정에서 앱을 삭제하세요.
