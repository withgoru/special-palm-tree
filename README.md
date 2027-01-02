<p align="center">
	<picture>
		<source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
		<img src="docs/images/logo-light.svg" alt="Snagfeed" width="360">
	</picture>
</p>

# special-palm-tree

RSS 새 글과 나중에 볼 링크를 한곳에 모으고 Discord로 받아 보는 작은 웹 서비스입니다. 개인용으로 만들었고, 초대한 메일 주소만 가입합니다. 화면은 한국어와 영어입니다.

## 할 수 있는 일

- **피드:** RSS/Atom 주소나 사이트 주소로 구독합니다. OPML로 가져오고 내보냅니다.
- **Discord 전송:** 30분마다 새 글을 확인해 내 webhook으로 보냅니다. 피드마다 끌 수 있습니다.
- **링크:** 주소를 붙여 넣거나 아이폰 공유 메뉴의 단축어로 담습니다. 메모와 알림 날짜를 달 수 있습니다.
- **Reader:** 브라우저에서 본문 글자만 뽑아 기기에 두고 오프라인에서 읽습니다.

자세한 동작과 한도는 [docs/prd.md](docs/prd.md)에 있습니다.

## 구성

| 폴더 | 내용 |
|---|---|
| [backend/](backend/) | Python 3.14, FastAPI, SQLite. API와 주기 작업 |
| [frontend/](frontend/) | SvelteKit(정적 빌드), PWA |
| [deploy/](deploy/) | Google Compute Engine VM 한 대에 설치하는 파일(Caddy, systemd) |

`main`에 머지하면 VM이 알아서 배포합니다. 설치와 운영은 [docs/operations.md](docs/operations.md)를 봅니다.

## 로컬 실행

필요한 것: [uv](https://docs.astral.sh/uv/), Node.js 22.19 이상.

처음 한 번, 준비하고 키를 만들어 둡니다. `backend/data/`는 git에 올라가지 않습니다. 키를 다시 만들면 저장한 webhook을 읽을 수 없으니 파일을 그대로 씁니다.

```bash
cd backend && uv sync --locked && uv run python src/migrate.py   # SQLite: backend/data/app.db
[ -f data/local.env ] || printf 'AUTH_SECRET=%s\nWEBHOOK_KEY=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > data/local.env
```

터미널 1, API:

```bash
cd backend && set -a && . data/local.env && set +a
export TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA   # Cloudflare 공개 시험용 키
MAIL_CONSOLE=1 uv run uvicorn --app-dir src api.app:app --host 127.0.0.1 --port 8000
```

터미널 2, 화면:

```bash
cd frontend && cp .env.example .env && npm ci && npm run dev
```

로그인하려면 내 메일 주소를 한 번 초대합니다(소문자로 적습니다). 로그인 코드는 메일 대신 터미널 1에 출력됩니다.

```bash
cd backend && uv run python -c "import sqlite3; c = sqlite3.connect('data/app.db'); c.execute('INSERT INTO invites (email) VALUES (?)', ('me@example.com',)); c.commit()"
```

피드 수집, 링크 제목 채우기, Discord 전송은 주기 작업이 합니다. 로컬에서는 필요할 때 한 번씩, API와 같은 키로 실행합니다.

```bash
cd backend && set -a && . data/local.env && set +a && uv run python src/job.py
```

## 검사

```bash
cd backend && uv sync --locked && uv run ruff check && uv run ruff format --check && uv run pyright && uv run pytest
```

```bash
cd frontend && npm ci && npm run lint && npm run check && npm test && npm run build
```

## 문서

- [PRD](docs/prd.md) · [화면 흐름](docs/user-flow.md) · [디자인 시스템](docs/design-system.md) · [기술 설계](docs/design.md) · [운영](docs/operations.md)
- 개발 원칙: [CONTRIBUTING.md](CONTRIBUTING.md)

## 라이선스

[MIT](LICENSE)
