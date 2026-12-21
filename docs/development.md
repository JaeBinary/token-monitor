# 개발 및 빌드

[시작하기](../README.md) · [사용법과 문제 해결](guide.md)

## 프로젝트 구조

프로젝트 루트에는 용도별로 세 폴더가 있습니다. 설치 파일은 저장소가 아니라 [릴리스](https://github.com/JaeBinary/token-monitor/releases)로 배포합니다.

| 경로 | 내용 |
| --- | --- |
| [src/](../src/) | [Android 앱](../src/android/), [Windows 프로그램](../src/windows/), [개발 스크립트](../src/scripts/) |
| [assets/](../assets/) | 앱에서 사용하는 [Pretendard 글꼴](../assets/fonts/)과 [카드 아이콘](../assets/icons/) |
| [docs/](./) | [사용법](guide.md), 개발 문서와 [실행 화면](images/) |

Android의 [WebView 화면](../src/android/assets/ui/)은 HTML, CSS, JavaScript로 작성합니다. Windows의 [빌드 설정](../src/windows/packaging/)과 [테스트](../src/windows/tests/)는 해당 프로그램의 소스와 함께 관리합니다.

[release.json](../release.json)에는 두 앱의 공통 버전과 Android 버전 코드가 들어 있습니다. 빌드 도구와 임시 파일은 로컬 전용 `.local/`에 저장하고 Git에서 제외합니다.

## PowerShell 스크립트

`.ps1`은 PowerShell이 실행하는 명령 파일입니다. 일반 설치에는 필요 없습니다.

| 파일 | 용도 |
| --- | --- |
| [prepare-tools.ps1](../src/scripts/prepare-tools.ps1) | JDK 17과 Android 빌드 도구를 `.local\tools\`에 받고 SHA-256을 확인합니다. |
| [build-android.ps1](../src/scripts/build-android.ps1) | Front 앱을 빌드하고 서명을 검증한 뒤 `.local\dist\token-monitor.apk`를 만듭니다. |
| [build-windows.ps1](../src/scripts/build-windows.ps1) | Python 빌드 환경을 준비하고 테스트를 거쳐 `.local\dist\token-monitor-setup.exe`를 만듭니다. |
| [publish-release.ps1](../src/scripts/publish-release.ps1) | 두 설치 파일을 GitHub 릴리스 `v<버전>`으로 올리고 설명에 설치 방법과 SHA-256을 적습니다. |
| [deploy-front.ps1](../src/scripts/deploy-front.ps1) | adb로 연결한 Front에 APK를 설치하고 선택에 따라 홈 앱을 설정합니다. |
| [pin-front-wifi.ps1](../src/scripts/pin-front-wifi.ps1) | Front가 특정 무선 액세스 포인트를 사용하도록 고정하거나 해제합니다. 옵션 없이 실행하면 현재 상태만 확인합니다. |

## 빌드

Windows PowerShell에서 저장소 루트를 기준으로 실행합니다. Windows 빌드에는 Python 3.14 x64가 필요합니다.

```powershell
.\src\scripts\prepare-tools.ps1
.\src\scripts\build-android.ps1 -SideBySide
.\src\scripts\build-windows.ps1
```

- **Android** 서명 키는 첫 빌드 때 `%LOCALAPPDATA%\TokenMonitor\signing\`에 생성됩니다. 업데이트에 같은 키가 필요합니다. v1.5.0 배포본은 `-SideBySide`를 사용한 `com.jaebinary.tokenmonitor.secure` 패키지입니다. 옵션을 생략하면 1.4.x의 패키지명이 사용됩니다.
- **Windows** 빌드는 `.local\tools\pyinstaller\`에 가상 환경을 만들고 [빌드 의존성](../src/windows/packaging/requirements-build.txt)을 설치합니다.
- [release.json](../release.json)의 버전과 [AndroidManifest.xml](../src/android/AndroidManifest.xml)의 버전 이름·코드, [agent.py](../src/windows/agent.py)의 `VERSION`을 맞추세요. 빌드 결과는 `.local\dist\`에 생기며 Git에 올리지 않습니다.

## 배포

두 빌드를 마치고 변경 사항을 푸시한 뒤 실행합니다. [GitHub CLI](https://cli.github.com/)에 로그인(`gh auth login`)돼 있어야 합니다.

```powershell
.\src\scripts\publish-release.ps1 -NotesFile <이번 변경 사항.md>
```

현재 커밋에 `v<버전>` 태그를 붙인 최신 릴리스를 만들고 두 파일을 올립니다. 설명에는 변경 사항, [설치 안내](../src/scripts/release-notes.md), 두 파일의 SHA-256이 들어갑니다. README의 다운로드 링크는 항상 최신 릴리스를 가리킵니다.

## 테스트와 미리보기

Windows 빌드 환경을 사용하면 PySide6 화면 테스트까지 실행됩니다. 일반 Python에서 PySide6가 없으면 화면 테스트는 건너뜁니다.

```powershell
$python = '.\.local\tools\pyinstaller\Scripts\python.exe'
& $python -I -B -m unittest discover -s src\windows\tests
& $python -I -B src\windows\desktop.py --preview .local\build\preview-shots
& $python -I src\scripts\preview-front.py --demo
```

미리보기는 예시 데이터로 `.local\build\preview-shots\`에 PNG를 저장합니다. Front 렌더링에는 Edge 또는 Chrome이 필요합니다. `--dark`를 추가하면 다크 테마로, `--demo`를 빼면 이 PC의 사용량으로 표시합니다.

소스에서 직접 실행하려면 `& $python -I -B src\windows\desktop.py`로 창을 열거나 `& $python -I -B src\windows\cli.py status`로 연결 상태를 확인하세요. 설치본의 명령줄 프로그램은 `%LOCALAPPDATA%\Programs\TokenMonitor\token-monitor-cli.exe`입니다.

## 사용량 데이터

[에이전트](../src/windows/agent.py)는 이 PC의 세션 기록을 1초마다 확인합니다. 새 응답이 있으면 바로, 변화가 없으면 10초마다 Front로 전송합니다. [인증서와 전송 코드](../src/windows/secure.py)는 TCP 9000에서 TLS 1.3을 사용합니다. 전송 데이터는 사용량, 한도, 모델명과 요금제명이며 프로젝트 폴더 이름과 PC 이름은 보내지 않습니다.

- **Claude Code**는 `~/.claude/projects`의 세션 기록과 [상태줄](../src/windows/statusline.py)이 전달하는 `rate_limits`를 사용합니다. Windows에서는 긴 경로에 저장된 하위 에이전트 세션도 집계합니다. `~/.claude.json`의 `cachedUsageUtilization`이 현재 계정과 일치하면 `fetchedAtMs`와 상태줄의 최근 관측 시각을 비교합니다. 새 값이 5분간 없으면 상태줄 설정에 동의한 사용자에 한해 네이티브 `~/.local/bin/claude.exe`의 `/usage`로 캐시 갱신을 시도합니다. `agent.json`에 `"claudeLimits": false`를 설정하면 이 백그라운드 조회를 끌 수 있습니다. `--once`와 `--print`는 별도 조회를 시작하지 않습니다.
- **Codex**는 `~/.codex/sessions`의 기록과 `codex app-server`가 제공하는 한도를 사용합니다. 에이전트는 1분마다 한도를 조회하고 세션 기록과 비교해 더 최근 값을 표시합니다.
- **설정과 로그**는 `%LOCALAPPDATA%\TokenMonitor\`에 있습니다. `agent.json`에서 `codex`에 실행 파일 경로를 지정하거나 `codexLimits`를 `false`로 설정해 세션 기록만 쓸 수 있습니다. 이 파일에는 DPAPI로 암호화한 `credentials`가 들어 있습니다.

## 기기 인증

- Windows는 새 페어링마다 별도의 클라이언트 인증서를 생성합니다. Android는 Keystore에서 서버 키를 생성합니다. 양쪽은 TLS 연결을 통해 개인 키의 보유를 증명합니다.
- 연결 코드가 표시되는 동안에만 새 인증서로 등록을 요청할 수 있습니다. 6자리 코드는 등록 요청에 쓰며 기기 확인을 대신할 수 없습니다. 두 기기에서 각각 계산한 서버와 클라이언트 인증서 지문의 결합 해시 중 앞 128비트를 대조해 승인합니다. 승인 제한 시간은 90초입니다.
- 등록한 PC는 저장한 서버 인증서만 신뢰하며 사용량을 보내기 전에 실제 인증서와 다시 비교합니다. Android는 등록한 PC 인증서 하나만 허용합니다. 기기 검색과 IP 변경은 인증서를 바꾸지 않습니다.
- TLS 내부 메시지는 4바이트 빅엔디언 길이와 UTF-8 JSON입니다. 연결마다 요청 하나를 수행합니다. 미등록 기기의 검색과 페어링 중에는 사용량 메시지를 허용하지 않습니다.
- 테스트는 Windows에서 `python -I -B -m unittest discover -s src/windows/tests`로 실행합니다. TLS 거부 테스트의 연결 실패 경고는 의도된 결과입니다.

## 개발 기기 관리

아래 두 스크립트는 adb로 연결한 Front를 관리할 때만 사용합니다. 연결된 기기가 한 대이고 이름이 `JBK-Front`이면 자동 선택합니다. 같은 기기의 IP와 mDNS 연결은 한 대로 셉니다. 그 외에는 `-Device <adb-serial>`로 대상을 지정하세요.

- `.\src\scripts\deploy-front.ps1`은 APK를 설치합니다. 기본 홈 앱을 유지하려면 `-NoHome`을, 별도 패키지는 `-SideBySide`를 추가하세요. 전송 권한은 앱에서 양쪽 인증번호를 대조하고 승인해야 부여됩니다.
- `.\src\scripts\pin-front-wifi.ps1`은 현재 Wi-Fi 고정 상태를 확인합니다. 같은 SSID의 주파수 대역을 오갈 때 연결이 끊긴다면 `-Bssid aa:bb:cc:dd:ee:ff`에 실제 BSSID를 지정할 수 있습니다. 고정한 공유기가 꺼져도 다른 대역으로 전환하지 않으므로 공유기를 바꾸기 전에 `-Clear`로 해제하세요.

## 디자인 출처

Front 화면은 [Toss Front 플러그인 템플릿](https://github.com/tossplace/toss-front-plugin-template/tree/aaa4560a4c941637ff763505a5fbbe10fcbb6d00)의 400×640 기준 화면과 Toss Design System을 참고했습니다. 글꼴은 [Pretendard](../assets/fonts/OFL.txt)이며, 카드에는 Claude 데스크톱 앱 로고와 [LobeHub의 Codex 아이콘](https://cdn.jsdelivr.net/npm/@lobehub/icons-static-png@2.7.0/dark/codex-color.png)을 사용합니다.
