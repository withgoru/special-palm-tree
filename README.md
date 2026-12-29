# special-palm-tree

문서: [docs/](docs/) · 개발 원칙: [CONTRIBUTING.md](CONTRIBUTING.md) · 운영: [docs/operations.md](docs/operations.md) · VM 배포 파일: [deploy/](deploy/)

## 로컬 실행

필요한 것: [uv](https://docs.astral.sh/uv/), Node.js 22.19 이상.

```bash
cd backend && uv sync --locked
uv run python src/migrate.py   # SQLite: backend/data/app.db
uv run uvicorn --app-dir src api.app:app --host 127.0.0.1 --port 8000   # API
uv run python src/job.py       # 주기 작업 한 번
```

```bash
cd frontend && npm ci && npm run dev
```

## 검사

```bash
cd backend && uv sync --locked && uv run ruff check && uv run ruff format --check && uv run pyright && uv run pytest
```

```bash
cd frontend && npm ci && npm run lint && npm run check && npm test && npm run build
```
