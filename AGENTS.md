# AGENTS.md

## Project

Self-hosted FastAPI service + static web dashboard that aggregates AI provider
balances and usage quotas. Intended as a central API endpoint for other clients
(e.g. a Tkinter desktop viewer).

## Structure

- `app/` – Python 3.12 application
  - `config.py` – ENV-based settings
  - `providers.py` – upstream fetchers (Merge, OpenRouter, OpenCode Go, TokenHarbor)
  - `service.py` – background poller and in-memory snapshot
  - `main.py` – FastAPI factory (`/`, `/api/usage`, `/api/health`)
  - `static/index.html` – dashboard (no external dependencies)
  - `static/favicon.{svg,ico}`, `static/apple-touch-icon.png` – favicon assets
- `clients/tk/ai-usage-tk.py` – standalone stdlib-only Tk client (Python 3.9+,
  copied manually to display hosts; no secrets, only `GET /api/usage`)
- `tests/` – pytest suite with mocked HTTP transports and client tests
- `start-dev.sh` – local development start without Docker
- `Dockerfile`, `docker-compose.example.yml` – container/deployment
- `.github/workflows/build.yml` – tests + GHCR image build (`linux/amd64`)

## Commands

- Tests: `.venv/bin/pytest`
- Lint/format: `.venv/bin/ruff check .` and `.venv/bin/ruff format --check .`
- Local start: `./start-dev.sh` (creates `.venv`, loads `.env`, port 8091)
- Container build: `docker build -t ai-usage .`

## Conventions

- Never commit credentials or state; `.env`, `data/` (incl. `th.cookies` and
  `or_baseline.json`) and `docker-compose.yml` are git-ignored.
- No Co-Authored-By lines in commits.
- No code comments unless requested.
- Python formatted with Ruff (line-length 100, double quotes).
- `clients/tk/ai-usage-tk.py` must stay Python 3.9 compatible, stdlib-only
  (`tkinter` imported lazily inside `run_ui`), and independent of `app/`.
- Keep implementation generic/public; deployment specifics live in the ops repo.

## License

MIT License - Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
- Full text in `LICENSE`
- License headers in all source code files
