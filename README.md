# special-palm-tree

문서: [docs/](docs/) · 개발 원칙: [CONTRIBUTING.md](CONTRIBUTING.md) · 운영: [docs/operations.md](docs/operations.md)

## 로컬 실행

필요한 것: [uv](https://docs.astral.sh/uv/), Node.js 22.19 이상.

```bash
(cd frontend && npm ci && npm run build)
cd backend && npm ci && uv run pywrangler dev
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
