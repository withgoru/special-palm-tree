<p align="center">
	<picture>
		<source media="(prefers-color-scheme: dark)" srcset="frontend/src/lib/assets/logo-dark.svg">
		<img src="frontend/src/lib/assets/logo-light.svg" alt="" width="360">
	</picture>
</p>

<h1 align="center">Snagfeed: new posts and saved links, sent to your Discord</h1>

<p align="center">
	<a href="https://github.com/withgoru/snagfeed/actions/workflows/ci.yml"><img src="https://github.com/withgoru/snagfeed/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
	<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
	<img src="https://img.shields.io/badge/python-3.14-3776ab" alt="Python 3.14">
	<img src="https://img.shields.io/badge/SvelteKit-PWA-ff3e00" alt="SvelteKit PWA">
</p>

Snagfeed is a small, self-hosted web service that collects RSS/Atom feeds and the links you want to read later, and delivers them to a Discord channel. It runs on one small virtual machine with SQLite. Accounts are invite-only, and the interface is in English and Korean.

<p align="center">
	<img src="docs/images/screens.png" alt="The Posts screen with unread feed items, and the Links screen with saved links and their memos (example data)" width="600">
</p>

## Getting started

- [Run it on your computer](#run-it-on-your-computer) →
- [Install and operate it on a server](docs/operations.md) (in Korean) →

## Features

- Subscribe by feed address or site address
- OPML import and export
- Discord delivery through your own webhook, with a switch per feed
- Save links by pasting them, or from the iPhone share sheet with a Shortcut
- A memo and a reminder date on each link
- Reader: article text kept on your device, readable offline
- Installable web app, with pull to refresh on the iPhone home screen
- Sign in with a code sent by email, no password
- Invite list for the owner

See the [product requirements](docs/prd.md) for the exact behaviour and limits (in Korean) →

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.19 or later.

Prepare the database and the keys once. `backend/data/` is not tracked by git. Keep the key file: with new keys, a stored webhook cannot be read.

```bash
cd backend && uv sync --locked && uv run python src/migrate.py   # SQLite: backend/data/app.db
[ -f data/local.env ] || printf 'AUTH_SECRET=%s\nWEBHOOK_KEY=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > data/local.env
```

Start the API in one terminal. The Turnstile key below is Cloudflare's public test key.

```bash
cd backend && set -a && . data/local.env && set +a
export TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA
MAIL_CONSOLE=1 uv run uvicorn --app-dir src api.app:app --host 127.0.0.1 --port 8000
```

Start the web app in another.

```bash
cd frontend && cp .env.example .env && npm ci && npm run dev
```

## Examples

Invite your own address (in lower case) so that you can sign in. The sign-in code is printed in the API's terminal instead of being mailed:

```bash
cd backend && uv run python -c "import sqlite3; c = sqlite3.connect('data/app.db'); c.execute('INSERT INTO invites (email) VALUES (?)', ('me@example.com',)); c.commit()"
```

Fetch feeds, read link titles and send to Discord once. On a server a timer does this; locally, run it when you need it, with the same keys as the API:

```bash
cd backend && set -a && . data/local.env && set +a && uv run python src/job.py
```

Check the backend before a pull request:

```bash
cd backend && uv sync --locked && uv run ruff check && uv run ruff format --check && uv run pyright && uv run pytest
```

Check the frontend:

```bash
cd frontend && npm ci && npm run lint && npm run check && npm test && npm run build
```

## How it is built

| Folder | Contents |
|---|---|
| [backend/](backend/) | Python, FastAPI, SQLite: the API and the periodic job |
| [frontend/](frontend/) | SvelteKit, built as static files, installable as a PWA |
| [deploy/](deploy/) | Files for one Google Compute Engine VM (Caddy, systemd) |

Every merge to `main` is deployed by the VM itself once CI has passed.

## Documentation

The documents are written in Korean.

- [Product requirements](docs/prd.md)
- [Screen flows](docs/user-flow.md)
- [Design system](docs/design-system.md)
- [Technical design](docs/design.md)
- [Operations](docs/operations.md)

## Contributing

Work is planned in issues and merged through pull requests, with Conventional Commits in English. Bug reports and ideas are welcome as issues.

See the [contribution guide](CONTRIBUTING.md) (in Korean) →

## License

[MIT](LICENSE)
