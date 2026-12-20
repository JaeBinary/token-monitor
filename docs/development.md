# 개발 및 빌드

[시작하기](../README.md) · [사용법과 문제 해결](guide.md)

## 프로젝트 구조

| 경로 | 역할 |
| --- | --- |
| [android/](../android/) | 토스 프론트 앱. Java 코드가 PC에서 사용량을 받아 [WebView 대시보드](../android/assets/ui/)에 전달합니다. |
| [windows/](../windows/) | PC 창(`desktop.py`), 에이전트(`agent.py`), 명령줄(`cli.py`)과 공통 로직(`control.py`) |
| [windows/packaging/](../windows/packaging/) | PyInstaller 설정, 설치 프로그램, 빌드 의존성 |
| [scripts/](../scripts/) | 빌드 도구 준비, 빌드, 기기 배포용 PowerShell 스크립트 |
| [tools/](../tools/) | Front 화면 미리보기와 Wi-Fi 설정 도구 |
| [brand/](../brand/) | Pretendard 글꼴과 아이콘 |
| [tests/](../tests/) | 사용량 집계, 연결, 상태줄, Windows 화면 테스트 |

## 빌드

Windows PowerShell에서 저장소 루트를 기준으로 실행합니다. Windows 빌드에는 Python 3.14 x64가 필요합니다.

```powershell
.\scripts\prepare-tools.ps1
.\scripts\build-android.ps1
.\scripts\build-windows.ps1
```

- **Android** 도구 준비 단계에서 JDK 17과 Android 빌드 도구를 `.tools\`에 받고 SHA-256을 확인합니다. APK 서명 키는 첫 빌드 때 `%LOCALAPPDATA%\TokenMonitor\signing\`에 생성됩니다. 업데이트에 같은 키가 필요합니다.
- **Windows** 빌드는 `.tools\pyinstaller\`에 가상 환경을 만들고 [빌드 의존성](../windows/packaging/requirements-build.txt)을 설치한 뒤 테스트를 실행합니다.
- [release.json](../release.json)의 버전과 [AndroidManifest.xml](../android/AndroidManifest.xml)의 버전 이름·코드, [agent.py](../windows/agent.py)의 `VERSION`을 맞추세요. 결과물은 `dist\<버전>\token-monitor.apk`와 `dist\<버전>\token-monitor-setup.exe`입니다.

## 테스트와 미리보기

Windows 빌드 환경을 사용하면 PySide6 화면 테스트까지 실행됩니다. 일반 Python에서 PySide6가 없으면 화면 테스트는 건너뜁니다.

```powershell
$python = '.\.tools\pyinstaller\Scripts\python.exe'
& $python -I -m unittest discover -s tests
& $python -I windows\desktop.py --preview .build\preview-shots
& $python -I tools\preview-front.py --demo
```

미리보기는 예시 데이터로 `.build\preview-shots\`에 PNG를 저장합니다. Front 렌더링에는 Edge 또는 Chrome이 필요합니다. `--dark`를 추가하면 다크 테마로, `--demo`를 빼면 이 PC의 사용량으로 표시합니다.

소스에서 직접 실행하려면 `& $python -I windows\desktop.py`로 창을 열거나 `& $python -I windows\cli.py status`로 연결 상태를 확인하세요. 설치본의 명령줄 프로그램은 `%LOCALAPPDATA%\Programs\TokenMonitor\token-monitor-cli.exe`입니다.

## 사용량 데이터

[에이전트](../windows/agent.py)는 이 PC의 세션 기록을 1초마다 확인합니다. 새 응답이 있으면 바로, 변화가 없으면 10초마다 Front의 `/v1/snapshot`으로 전송합니다. 로컬 네트워크에서 HTTP와 접속 키를 사용합니다. 전송 데이터에는 사용량, 한도, PC 이름과 최근 작업한 프로젝트명이 포함됩니다.

- **Claude Code**는 `~/.claude/projects`의 세션 기록과 [상태줄](../windows/statusline.py)이 전달하는 `rate_limits`를 사용합니다. 요금제명은 `~/.claude.json`의 계정 정보에서 가져옵니다.
- **Codex**는 `~/.codex/sessions`의 기록과 `codex app-server`가 제공하는 한도를 사용합니다. 에이전트는 1분마다 한도를 조회하고 세션 기록과 비교해 더 최근 값을 표시합니다.
- **설정과 로그**는 `%LOCALAPPDATA%\TokenMonitor\`에 있습니다. `agent.json`에서 `codex`에 실행 파일 경로를 지정하거나 `codexLimits`를 `false`로 설정해 세션 기록만 쓸 수 있습니다. 이 파일에는 Front 접속 키도 들어 있습니다.

## 개발 기기 관리

adb로 연결한 Front에 직접 설치할 때만 아래 스크립트를 사용합니다. 연결된 기기가 한 대이고 이름이 `JBK-Front`이면 자동 선택합니다. 같은 기기의 IP와 mDNS 연결은 한 대로 셉니다. 그 외에는 `-Device <adb-serial>`로 대상을 지정하세요.

- `.\scripts\deploy-front.ps1`은 APK를 설치하고 접속 키와 PC 설정을 저장합니다. 기본 홈 앱을 유지하려면 `-NoHome`을 추가하세요.
- `.\scripts\pin-front-wifi.ps1`은 현재 Wi-Fi 고정 상태를 확인합니다. 같은 SSID의 주파수 대역을 오갈 때 연결이 끊긴다면 `-Bssid aa:bb:cc:dd:ee:ff`에 실제 BSSID를 지정할 수 있습니다. 고정한 공유기가 꺼져도 다른 대역으로 전환하지 않으므로 공유기를 바꾸기 전에 `-Clear`로 해제하세요.

## 디자인 출처

Front 화면은 [Toss Front 플러그인 템플릿](https://github.com/tossplace/toss-front-plugin-template/tree/aaa4560a4c941637ff763505a5fbbe10fcbb6d00)의 400×640 기준 화면과 Toss Design System을 참고했습니다. 글꼴은 [Pretendard](../brand/fonts/OFL.txt)이며, 카드에는 Claude 데스크톱 앱 로고와 [LobeHub의 Codex 아이콘](https://cdn.jsdelivr.net/npm/@lobehub/icons-static-png@2.7.0/dark/codex-color.png)을 사용합니다.
