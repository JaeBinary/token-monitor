# 개발 및 빌드

[시작하기](../../README.md) · [사용법과 문제 해결](guide.md)

## 프로젝트 구조

[download/](../../download/)에는 배포용 APK와 Windows 설치 EXE를, [src/](../)에는 빌드에 필요한 소스와 도구를 둡니다.

| 경로 | 역할 |
| --- | --- |
| [src/android/](../android/) | 토스 프론트 앱. Java 코드가 PC에서 사용량을 받아 [WebView 대시보드](../android/assets/ui/)에 전달합니다. |
| [src/windows/](../windows/) | PC 창(`desktop.py`), 에이전트(`agent.py`), 명령줄(`cli.py`)과 공통 로직(`control.py`) |
| [src/windows/packaging/](../windows/packaging/) | PyInstaller 설정, 설치 프로그램, 빌드 의존성 |
| [src/windows/tests/](../windows/tests/) | 사용량 집계, 연결, 상태줄, Windows 화면 테스트 |
| [src/docs/](./) | 사용법, 개발 문서, 실행 화면 이미지 |
| [src/scripts/](../scripts/) | 빌드, Front 화면 미리보기, 기기 관리에 쓰는 스크립트와 보조 도구 |
| [src/brand/](../brand/) | Pretendard 글꼴과 아이콘 |
| [src/release.json](../release.json) | 두 앱의 공통 버전과 Android 버전 코드 |

빌드할 때 생성되는 도구와 임시 파일은 `src/.local/`에 모아 두며 Git에서 제외합니다.

## PowerShell 스크립트

`.ps1`은 PowerShell이 실행하는 명령 파일입니다. 일반 설치에는 필요 없습니다.

| 파일 | 용도 |
| --- | --- |
| [prepare-tools.ps1](../scripts/prepare-tools.ps1) | JDK 17과 Android 빌드 도구를 `src\.local\tools\`에 받고 SHA-256을 확인합니다. |
| [build-android.ps1](../scripts/build-android.ps1) | Front 앱을 빌드하고 서명을 검증한 뒤 [APK](../../download/token-monitor.apk)를 갱신합니다. |
| [build-windows.ps1](../scripts/build-windows.ps1) | Python 빌드 환경을 준비하고 테스트를 거쳐 [Windows 설치 파일](../../download/token-monitor-setup.exe)을 갱신합니다. |
| [deploy-front.ps1](../scripts/deploy-front.ps1) | adb로 연결한 Front에 APK를 설치하고 접속 키와 기본 홈 앱을 설정합니다. |
| [pin-front-wifi.ps1](../scripts/pin-front-wifi.ps1) | Front가 특정 무선 액세스 포인트를 사용하도록 고정하거나 해제합니다. 옵션 없이 실행하면 현재 상태만 확인합니다. |

## 빌드

Windows PowerShell에서 저장소 루트를 기준으로 실행합니다. Windows 빌드에는 Python 3.14 x64가 필요합니다.

```powershell
.\src\scripts\prepare-tools.ps1
.\src\scripts\build-android.ps1
.\src\scripts\build-windows.ps1
```

- **Android** 서명 키는 첫 빌드 때 `%LOCALAPPDATA%\TokenMonitor\signing\`에 생성됩니다. 업데이트에 같은 키가 필요합니다.
- **Windows** 빌드는 `src\.local\tools\pyinstaller\`에 가상 환경을 만들고 [빌드 의존성](../windows/packaging/requirements-build.txt)을 설치합니다.
- [release.json](../release.json)의 버전과 [AndroidManifest.xml](../android/AndroidManifest.xml)의 버전 이름·코드, [agent.py](../windows/agent.py)의 `VERSION`을 맞추세요. 배포 전 두 빌드를 모두 실행해 `download\`의 버전을 맞춥니다.

## 테스트와 미리보기

Windows 빌드 환경을 사용하면 PySide6 화면 테스트까지 실행됩니다. 일반 Python에서 PySide6가 없으면 화면 테스트는 건너뜁니다.

```powershell
$python = '.\src\.local\tools\pyinstaller\Scripts\python.exe'
& $python -I -m unittest discover -s src\windows\tests
& $python -I src\windows\desktop.py --preview src\.local\build\preview-shots
& $python -I src\scripts\preview-front.py --demo
```

미리보기는 예시 데이터로 `src\.local\build\preview-shots\`에 PNG를 저장합니다. Front 렌더링에는 Edge 또는 Chrome이 필요합니다. `--dark`를 추가하면 다크 테마로, `--demo`를 빼면 이 PC의 사용량으로 표시합니다.

소스에서 직접 실행하려면 `& $python -I src\windows\desktop.py`로 창을 열거나 `& $python -I src\windows\cli.py status`로 연결 상태를 확인하세요. 설치본의 명령줄 프로그램은 `%LOCALAPPDATA%\Programs\TokenMonitor\token-monitor-cli.exe`입니다.

## 사용량 데이터

[에이전트](../windows/agent.py)는 이 PC의 세션 기록을 1초마다 확인합니다. 새 응답이 있으면 바로, 변화가 없으면 10초마다 Front의 `/v1/snapshot`으로 전송합니다. 로컬 네트워크에서 HTTP와 접속 키를 사용합니다. 전송 데이터에는 사용량, 한도, PC 이름과 최근 작업한 프로젝트명이 포함됩니다.

- **Claude Code**는 `~/.claude/projects`의 세션 기록과 [상태줄](../windows/statusline.py)이 전달하는 `rate_limits`를 사용합니다. 요금제명은 `~/.claude.json`의 계정 정보에서 가져옵니다.
- **Codex**는 `~/.codex/sessions`의 기록과 `codex app-server`가 제공하는 한도를 사용합니다. 에이전트는 1분마다 한도를 조회하고 세션 기록과 비교해 더 최근 값을 표시합니다.
- **설정과 로그**는 `%LOCALAPPDATA%\TokenMonitor\`에 있습니다. `agent.json`에서 `codex`에 실행 파일 경로를 지정하거나 `codexLimits`를 `false`로 설정해 세션 기록만 쓸 수 있습니다. 이 파일에는 Front 접속 키도 들어 있습니다.

## 개발 기기 관리

아래 두 스크립트는 adb로 연결한 Front를 관리할 때만 사용합니다. 연결된 기기가 한 대이고 이름이 `JBK-Front`이면 자동 선택합니다. 같은 기기의 IP와 mDNS 연결은 한 대로 셉니다. 그 외에는 `-Device <adb-serial>`로 대상을 지정하세요.

- `.\src\scripts\deploy-front.ps1`은 APK를 설치하고 접속 키와 PC 설정을 저장합니다. 기본 홈 앱을 유지하려면 `-NoHome`을 추가하세요.
- `.\src\scripts\pin-front-wifi.ps1`은 현재 Wi-Fi 고정 상태를 확인합니다. 같은 SSID의 주파수 대역을 오갈 때 연결이 끊긴다면 `-Bssid aa:bb:cc:dd:ee:ff`에 실제 BSSID를 지정할 수 있습니다. 고정한 공유기가 꺼져도 다른 대역으로 전환하지 않으므로 공유기를 바꾸기 전에 `-Clear`로 해제하세요.

## 디자인 출처

Front 화면은 [Toss Front 플러그인 템플릿](https://github.com/tossplace/toss-front-plugin-template/tree/aaa4560a4c941637ff763505a5fbbe10fcbb6d00)의 400×640 기준 화면과 Toss Design System을 참고했습니다. 글꼴은 [Pretendard](../brand/fonts/OFL.txt)이며, 카드에는 Claude 데스크톱 앱 로고와 [LobeHub의 Codex 아이콘](https://cdn.jsdelivr.net/npm/@lobehub/icons-static-png@2.7.0/dark/codex-color.png)을 사용합니다.
