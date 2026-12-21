# Token Monitor

토스 프론트에서 **Claude Code와 ChatGPT Codex의 남은 한도, 초기화 시각, 오늘 사용한 토큰**을 한눈에 확인합니다.

**[토스 프론트 APK 다운로드](https://github.com/JaeBinary/token-monitor/releases/latest/download/token-monitor.apk)** · **[Windows 설치 파일 다운로드](https://github.com/JaeBinary/token-monitor/releases/latest/download/token-monitor-setup.exe)** · [릴리스와 SHA-256](https://github.com/JaeBinary/token-monitor/releases/latest)

**1.4.x에서 전환하는 경우** 새 APK는 별도 앱으로 설치됩니다. [전환 안내](docs/guide.md#업데이트와-제거)에 따라 구버전 실행을 중지하고 양쪽을 다시 페어링하세요.

<p align="center">
  <a href="docs/images/front.png"><img src="docs/images/front.png" height="312" alt="Claude Code의 5시간·주간 한도와 ChatGPT Codex Pro 100의 주간 한도"></a>
  <a href="docs/images/windows.png"><img src="docs/images/windows.png" height="312" alt="Windows에서 확인하는 Front 연결, 에이전트, Claude Code 상태줄"></a>
</p>

위 예시는 Claude Code의 5시간·주간 한도와 Codex의 주간 한도를 보여 줍니다. [ChatGPT Pro 100·200·500](https://help.openai.com/ko-kr/articles/9793128-about-chatgpt-pro-tiers)은 ChatGPT와 Codex가 주간 기본 제공량을 공유하며, 이 제공량에는 5시간 한도가 없습니다.

## 설치 및 연결

1. **토스 프론트**에 APK를 설치하고 **Agentic AI 실시간 사용량**을 엽니다.
2. **같은 Wi-Fi의 Windows PC**에서 설치 파일을 실행합니다.
3. [PC 연결 화면](docs/images/connect.png)에서 Front를 선택하고 기기에 표시된 **6자리 코드**를 입력한 뒤 **연결**을 누릅니다.
4. PC와 Front에 표시된 두 줄의 인증번호가 모두 일치할 때만 90초 이내에 양쪽에서 **일치함**을 누릅니다.

PC와 Front는 서로 등록한 인증서로 TLS 1.3 연결을 확인한 뒤 사용량을 주고받습니다. 두 앱은 다크 모드로 시작합니다. Claude 한도를 보려면 **Claude Code 상태줄 설정**을 켜세요. PC 창을 닫아도 에이전트는 계속 실행됩니다.

[사용법과 문제 해결](docs/guide.md) · [보안과 파일 확인](docs/guide.md#보안과-개인정보) · [빌드와 프로젝트 구조](docs/development.md)
