# npoint

네이버페이 클릭 포인트(“포인트 받기”) 링크를 매일 자동으로 열어 적립하고, 결과 요약을 웹훅으로 보내는 개인용 셀프호스팅 도구입니다.
웹 UI에서 상태 확인, 수동 실행, 브라우저 로그인(noVNC), 로그·실행 기록을 볼 수 있습니다.

*Self-hosted tool that claims Naver Pay click-point rewards daily with a real Chrome (Playwright) and reports results to a webhook. Korean UI.*

> **주의**
> - 비공식 도구입니다. 네이버·어미새와 관계없습니다. 자동화 접근은 각 서비스 약관에 어긋날 수 있고 계정 제재 위험이 있습니다. **본인 계정에서, 자기 책임으로** 쓰세요.
> - 누르는 것은 클릭 포인트 페이지(`campaign2.naver.com/npay/v2/click-point/`)의 “포인트 받기” 버튼뿐입니다. 광고 페이지에서는 아무것도 누르지 않고 몇 초 머문 뒤 돌아옵니다. 구매·결제·가입을 하지 않습니다.
> - 비밀번호를 저장하지 않습니다. 로그인은 웹 UI의 noVNC 화면에서 직접 하고, 세션만 브라우저 프로필에 남습니다.

## 동작

1. 어미새 `/ec` 게시판에서 오늘 `M/D 네이버포인트` 글을 찾아 클릭 포인트 링크만 뽑습니다(이벤트 ID 기준 중복 제거). `--links-file`로 직접 목록을 넣을 수도 있습니다.
2. Xvfb 가상 화면 위의 일반 Chrome을 모바일 모드로 띄웁니다(이 페이지는 PC 브라우저에 “잘못된 접근”을 냅니다). 로그인된 영구 프로필을 씁니다.
3. 링크마다 “포인트 받기” → 광고 페이지에서 6초 대기 → 복귀 후 화면 문구로 판정합니다. 링크 사이에 2~5초 랜덤 대기.
   - 받기 성공 / 이미 받음(`1회만 적립`) / 종료(`적립 기간이 아닙니다`) / 차단(`잘못된 접근`) / 로그인 필요 / `unknown`(스크린샷 저장)
4. 실제 적립액은 네이버페이 포인트 내역에서 읽어 `points`에 넣습니다.
5. 요약을 웹훅으로 POST합니다. 밖으로 나가는 요청만 있습니다.

## 웹훅

```json
{"date":"12/08","post":"https://eomisae.co.kr/...","total":14,"success":14,"already":0,"ended":0,"blocked":0,"unknown":0,
 "available":0,"login_required":false,"points":135,"points_entries":14,"balance":12345,"dry_run":false,"trigger":"schedule"}
```

헤더
- `Authorization: Bearer <secret>`
- `X-Timestamp`, `X-Signature = hex(HMAC-SHA256(secret, timestamp + "." + body))` — 서명을 검증하는 수신기용. 5분 넘은 타임스탬프는 거부하세요.
- `Idempotency-Key` — 자동 실행은 `npoint-MMDD`.

4xx는 즉시 중단, 그 외 실패는 4회 재시도 후 `data/unsent-*.json`에 남깁니다. 웹 UI에서 재전송할 수 있습니다.
`login_required: true`가 오면 웹 UI에서 다시 로그인하면 됩니다.

## 웹 UI

`npoint serve` (FastAPI, 기본 `:8740`)

- 상태(세션, 다음 실행), 지금 실행 / dry-run(누르지 않고 판정만) / 세션 확인
- 네이버 로그인: noVNC로 서버의 Chrome 화면을 엽니다. 15분 뒤 자동 종료. 한글은 “입력 전송” 칸으로 넣습니다(클립보드 + Ctrl+V).
- 실행 기록과 링크별 상세·스크린샷, 실시간 로그, 로그 파일
- 설정: 웹훅 URL·시크릿, 실행 시각(KST), 자동 실행 on/off
- 자동 실행은 앱 내부 스케줄러가 합니다(기본 08:05 KST, 서비스가 꺼져 있었다면 6시간 안에 한 번 따라잡음).

보안
- `NPOINT_WEB_TOKEN`이 없으면 시작하지 않습니다. 토큰으로 로그인하면 httponly 쿠키가 발급됩니다. VNC 웹소켓도 같은 쿠키가 필요하고 로그인 모드에서만 열립니다.
- x11vnc는 `127.0.0.1`에만 바인딩하고 앱이 웹소켓으로 중계합니다.
- **인터넷에 직접 노출하지 마세요.** 이 UI는 로그인된 네이버 세션을 조작할 수 있습니다. VPN(Tailscale 등) 안에서 HTTPS 리버스 프록시 뒤에 두고, 방화벽으로 프록시에서만 접근하게 하세요(`deploy/npoint.nft` 예시).

## 설치 (Debian/Ubuntu)

데이터센터 IP는 네이버에서 막힐 수 있어 집 서버(LXC/VM)를 권합니다.

```sh
apt install python3-venv xvfb x11vnc novnc fluxbox xdotool xclip fonts-noto-cjk
# Google Chrome: https://www.google.com/chrome/ (Playwright channel="chrome")
git clone https://github.com/tkfka1/npoint /opt/npoint && cd /opt/npoint
python3 -m venv .venv && .venv/bin/pip install -c requirements.lock -e .
cp .env.example .env && sed -i "s/^NPOINT_WEB_TOKEN=.*/NPOINT_WEB_TOKEN=$(openssl rand -hex 24)/" .env && chmod 600 .env
sed -i "s#./data#/opt/npoint/data#g" .env
cp deploy/npoint-xvfb.service deploy/npoint-wm.service deploy/npoint.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now npoint-xvfb npoint-wm npoint
```

그다음 웹 UI에 접속 → 네이버 로그인 → dry-run → 웹훅 설정.

CLI: `npoint links`(오늘 링크), `npoint run [--dry-run] [--links-file F] [--no-webhook]`, `npoint serve`. CLI 실행에는 `DISPLAY`(Xvfb)가 필요합니다.

## 개발

```sh
pip install -c requirements.lock -e '.[dev]' && pytest
```

## License

MIT

## 내 환경 설정 두기

실제 IP·도메인이 들어간 방화벽이나 서비스 파일은 `deploy/local/` 또는 `*.local.*` 이름으로 두세요. `.gitignore`에 들어 있어 커밋되지 않습니다. 시크릿은 `.env`(커밋 안 됨)나 웹 UI 설정(`data/settings.json`, 커밋 안 됨)에만 넣습니다.
