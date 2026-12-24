# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.

import importlib.util
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

CLIENT_PATH = Path(__file__).resolve().parents[1] / "clients" / "tk" / "ai-usage-tk.py"


def load_client():
    spec = importlib.util.spec_from_file_location("ai_usage_tk", CLIENT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


client = load_client()


@pytest.fixture
def api_server():
    state = {"requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"].append({"path": self.path, "headers": dict(self.headers)})
            if self.path == "/base/api/usage":
                body = json.dumps(
                    {"updated_at": "x", "providers": {"merge": {"status": "ok"}}}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(500)
                self.end_headers()

        def log_message(self, _format, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/base", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_resolve_api_url_precedence(tmp_path):
    env = {"HOME": str(tmp_path), "AI_USAGE_API_URL": "http://env.local:8091/"}
    config_file = tmp_path / ".config" / "ai-usage" / "tk.json"
    config_file.parent.mkdir(parents=True)
    config_file.write_text(json.dumps({"api_url": "http://file.local:8091/"}), encoding="utf-8")

    assert client.resolve_api_url("http://cli.local:8091/", env=env) == "http://cli.local:8091"
    assert client.resolve_api_url(None, env=env) == "http://env.local:8091"
    assert client.resolve_api_url(None, env={"HOME": str(tmp_path)}) == "http://file.local:8091"

    config_file.unlink()
    assert client.resolve_api_url(None, env={"HOME": str(tmp_path)}) == client.DEFAULT_API_URL


def test_resolve_api_url_rejects_invalid_values(tmp_path):
    config_file = tmp_path / "tk.json"
    config_file.write_text("{broken", encoding="utf-8")
    with pytest.raises(client.ConfigError):
        client.resolve_api_url(None, env={}, config_path=config_file)

    config_file.write_text(json.dumps({"api_url": 42}), encoding="utf-8")
    with pytest.raises(client.ConfigError):
        client.resolve_api_url(None, env={}, config_path=config_file)

    with pytest.raises(client.ConfigError):
        client.resolve_api_url("ftp://example.org", env={})

    with pytest.raises(client.ConfigError):
        client.resolve_api_url("http://example.org:8091/?x=1", env={})


def test_parse_and_countdown():
    now = datetime(2026, 12, 24, 21, 0, 0, tzinfo=timezone.utc)

    assert client.parse_iso("2026-12-24T21:48:51.000Z") == datetime(
        2026, 12, 24, 21, 48, 51, tzinfo=timezone.utc
    )
    assert client.countdown("2026-12-24T21:48:51.000Z", now) == "0h 48m"
    assert client.countdown("2026-12-30T07:15:59.06+00:00", now) == "5d 10h"
    assert client.countdown("2026-12-24T20:59:59+00:00", now) == "expired"
    assert client.countdown(now + timedelta(minutes=5), now) == "?"
    assert client.countdown("not-a-date", now) == "?"


def test_formatting_helpers():
    assert client.format_money(7.26568) == "$7.27"
    assert client.format_money(0) == "$0.00"
    assert client.format_money(None) == "-"
    assert client.format_money("bad") == "-"
    assert client.usage_text(0) == "$0.00 used\nthis month"
    assert client.usage_text(None) == "-"

    assert client.percent_label(12.6) == " 13%"
    assert client.percent_label(None) == "n/a"
    assert client.clamp_percent(-3) == 0
    assert client.clamp_percent(120) == 100
    assert client.clamp_percent("bad") == 0
    assert client.bar_level(79) == "ok"
    assert client.bar_level(80) == "warn"
    assert client.bar_level(100) == "err"
    assert client.bar_level(None) == "ok"

    assert client.short_error("upstream\n  timeout", 10) == "upstream ..."
    assert client.short_error("short", 10) == "short"


def test_fetch_usage_against_http_server(api_server):
    api_url, state = api_server
    payload = client.fetch_usage(api_url, timeout=3)

    assert payload["providers"]["merge"]["status"] == "ok"
    request = state["requests"][0]
    assert request["path"] == "/base/api/usage"
    assert request["headers"]["User-Agent"] == client.CLIENT_USER_AGENT
    assert request["headers"]["Accept"] == "application/json"

    with pytest.raises(client.ApiError):
        client.fetch_usage(api_url + "/missing", timeout=3)
