# AI Usage

Small self-hosted API and web dashboard that aggregates AI provider balances and
usage quotas in one place.

Currently supported providers:

- **Merge Gateway** – credits balance and monthly usage
- **OpenRouter** – credits balance and monthly usage
- **OpenCode Go** – rolling (5h), weekly and monthly quota bars
- **TokenHarbor** – Agent Pass and Free model usage bars (cookie session jar)

A provider is enabled as soon as its API key (or TokenHarbor cookie jar) is
set. Unconfigured providers are reported with `status: "not_configured"`.

## Features

- Polls all configured providers in the background (default every 5 minutes)
- Serves a single JSON snapshot at `GET /api/usage` (usable as a central API)
- Serves a small dark-themed dashboard at `GET /` with SVG/ICO/apple-touch
  favicon assets
- Keeps the last successful values on upstream errors and reports the error
- Refreshes the TokenHarbor session cookies from `Set-Cookie` response headers
- State lives in `DATA_DIR`: OpenRouter monthly baseline (`or_baseline.json`)
  and TokenHarbor cookie jar (`th.cookies`)

## Configuration

All settings are environment variables (see [`.env.example`](.env.example)):

| Variable | Default | Purpose |
| --- | --- | --- |
| `MERGE_MGMT_KEY` | empty | Merge Gateway management key |
| `OPENROUTER_MGMT_KEY` | empty | OpenRouter management key |
| `OPENCODE_GO_KEY` | empty | OpenCode Go API key |
| `POLL_INTERVAL_SECONDS` | `300` | Background poll interval |
| `REQUEST_TIMEOUT_SECONDS` | `10` | Upstream HTTP timeout |
| `DATA_DIR` | `/app/data` | Persistent state directory |
| `TOKENHARBOR_COOKIE_FILE` | `$DATA_DIR/th.cookies` | TokenHarbor session cookie jar |

Credentials and cookie jars are never committed; `.env` and `data/` are
git-ignored.

## API

`GET /api/usage` returns the current snapshot:

```json
{
  "updated_at": "2026-12-24T20:00:00+00:00",
  "poll_interval_seconds": 300,
  "providers": {
    "merge": {
      "configured": true,
      "status": "ok",
      "error": null,
      "checked_at": "2026-12-24T20:00:00+00:00",
      "updated_at": "2026-12-24T20:00:00+00:00",
      "balance_usd": 12.5,
      "usage_monthly": 3.25
    },
    "openrouter": {
      "configured": true,
      "status": "ok",
      "error": null,
      "checked_at": "2026-12-24T20:00:00+00:00",
      "updated_at": "2026-12-24T20:00:00+00:00",
      "balance": 13.5,
      "usage_monthly": 2.0
    },
    "opencode": {
      "configured": true,
      "status": "ok",
      "error": null,
      "checked_at": "2026-12-24T20:00:00+00:00",
      "updated_at": "2026-12-24T20:00:00+00:00",
      "rolling": {"percent": 13, "status": "ok", "resets_at": "..."},
      "weekly": {"percent": 80, "status": "warning", "resets_at": "..."},
      "monthly": {"percent": 100, "status": "exhausted", "resets_at": "..."}
    },
    "tokenharbor": {
      "configured": true,
      "status": "ok",
      "error": null,
      "checked_at": "2026-12-24T20:00:00+00:00",
      "updated_at": "2026-12-24T20:00:00+00:00",
      "pass_pct": 25,
      "free_pct": 70.5,
      "resets_at": "2026-01-01T00:00:00Z"
    }
  }
}
```

`status` is one of `pending`, `ok`, `error` or `not_configured`. On upstream
errors the previous values remain in the snapshot with `status: "error"` and an
`error` message.

The TokenHarbor cookie jar (`th.cookies`) holds the session cookie in the first
line; an optional second line overrides the User-Agent. Updated `Set-Cookie`
values are written back atomically (mode `600`) only after a successful JSON
response. The file is written by this service, so do not run another client
against the same session in parallel.

`GET /api/health` returns `{"status": "ok", "service": "ai-usage"}` for
container health checks.

The API is intentionally unauthenticated; run it only on a trusted network.

## Local development

```bash
cp .env.example .env
vim .env
./start-dev.sh
```

The script creates `.venv` if needed, installs the project with dev
dependencies, loads `.env`, and starts Uvicorn on `0.0.0.0:8091`
(`HOST=127.0.0.1 ./start-dev.sh` to restrict to loopback, extra arguments are
passed to Uvicorn, e.g. `--reload`).

```bash
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

## Docker / Compose

```bash
cp .env.example .env
vim .env
mkdir -p data && sudo chown 10001:10001 data
cp docker-compose.example.yml docker-compose.yml
sudo docker compose up -d
```

The image is published to `ghcr.io/skoelle/ai-usage:latest` (linux/amd64) by
GitHub Actions on every push to `main` and weekly.

The container runs as UID/GID `10001`. The bind-mounted `./data` directory must
be writable by that user. Place `th.cookies` there (mode `600`, owned by
`10001:10001`); OpenRouter's monthly baseline (`or_baseline.json`) is also
stored there when the `/keys` endpoint does not provide per-key monthly usage.

## Tk desktop client

`clients/tk/ai-usage-tk.py` is a standalone Tkinter dashboard for Python 3.9+
with no third-party dependencies. It contains no provider credentials and only
reads `GET /api/usage`; provider keys and cookie jars stay on the server.

Copy the single file wherever needed (e.g. a Raspberry Pi smart display with
`python3-tk` installed) and point it at the service:

```bash
mkdir -p ~/.config/ai-usage
echo '{"api_url": "http://ai-usage.local:8091"}' > ~/.config/ai-usage/tk.json
python3 ai-usage-tk.py
```

The API URL is resolved in this order: `--api-url`, `AI_USAGE_API_URL`, the
`api_url` field in `~/.config/ai-usage/tk.json`, then
`http://127.0.0.1:8091`. The client refreshes every 30 seconds, keeps the last
values on network errors, and closes with `q`.

## License

MIT License – Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de).
See [LICENSE](LICENSE).
