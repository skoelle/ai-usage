# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.

import json
from pathlib import Path

import httpx
import pytest

from app.providers import (
    ProviderError,
    fetch_merge,
    fetch_opencode,
    fetch_openrouter,
    fetch_tokenharbor,
)


def make_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_merge_uses_credits_and_keys():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        assert request.headers["user-agent"].startswith("ai-usage/")
        if request.url.path == "/v1/credits":
            return httpx.Response(200, json={"balance_usd": 12.5})
        if request.url.path == "/v1/keys":
            return httpx.Response(
                200,
                json={"data": [{"usage_monthly": 3.25}, {"usage_monthly": 1.75}, {}]},
            )
        return httpx.Response(404)

    with make_client(handler) as client:
        result = fetch_merge(client, "test-key")

    assert result == {"balance_usd": 12.5, "usage_monthly": 5.0}


def test_fetch_merge_tolerates_keys_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/credits":
            return httpx.Response(200, json={"balance_usd": 7})
        return httpx.Response(500, json={"error": "boom"})

    with make_client(handler) as client:
        result = fetch_merge(client, "test-key")

    assert result == {"balance_usd": 7.0, "usage_monthly": None}


def test_fetch_openrouter_sums_keys():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/credits":
            return httpx.Response(200, json={"data": {"total_credits": 20, "total_usage": 6.5}})
        if request.url.path == "/api/v1/keys":
            return httpx.Response(
                200, json={"data": [{"usage_monthly": 1.5}, {"usage_monthly": 2.0}]}
            )
        return httpx.Response(404)

    with make_client(handler) as client:
        result = fetch_openrouter(client, "test-key", Path("unused.json"))

    assert result == {"balance": 13.5, "usage_monthly": 3.5}


def test_fetch_openrouter_falls_back_to_persisted_baseline(tmp_path):
    usage = {"total": 4.0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/credits":
            return httpx.Response(
                200,
                json={"data": {"total_credits": 10, "total_usage": usage["total"]}},
            )
        return httpx.Response(500)

    baseline = tmp_path / "or_baseline.json"
    with make_client(handler) as client:
        first = fetch_openrouter(client, "test-key", baseline)
        usage["total"] = 6.0
        second = fetch_openrouter(client, "test-key", baseline)

    assert first == {"balance": 6.0, "usage_monthly": 0.0}
    assert second == {"balance": 4.0, "usage_monthly": 2.0}
    saved = json.loads(baseline.read_text(encoding="utf-8"))
    assert saved["usage"] == 4.0


def test_fetch_opencode_normalizes_quotas():
    payload = {
        "usage": {
            "rolling": {"percent": 12.6, "status": "ok", "resetsAt": "2026-01-01T00:00:00Z"},
            "weekly": {"percent": 80, "status": "warning", "resetsAt": "2026-01-02T00:00:00Z"},
            "monthly": {"percent": 100, "status": "exhausted", "resetsAt": "2026-02-01T00:00:00Z"},
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/zen/go/v1/usage"
        return httpx.Response(200, json=payload)

    with make_client(handler) as client:
        result = fetch_opencode(client, "test-key")

    assert result["rolling"] == {
        "percent": 13,
        "status": "ok",
        "resets_at": "2026-01-01T00:00:00Z",
    }
    assert result["monthly"]["percent"] == 100
    assert result["monthly"]["status"] == "exhausted"


def test_fetch_merge_raises_provider_error_on_http_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="bad gateway")

    with make_client(handler) as client, pytest.raises(ProviderError):
        fetch_merge(client, "test-key")


def test_fetch_tokenharbor_sends_cookies_and_refreshes_jar(tmp_path):
    cookie_file = tmp_path / "th.cookies"
    cookie_file.write_text("session=old; theme=dark\nTestAgent/1.0\n", encoding="utf-8")
    cookie_file.chmod(0o600)

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://tokenharbor.ai/api/me/free-tier"
        assert request.headers["cookie"] == "session=old; theme=dark"
        assert request.headers["user-agent"] == "TestAgent/1.0"
        assert request.headers["referer"] == "https://tokenharbor.ai/dashboard"
        return httpx.Response(
            200,
            json={"plan_used_pct": 25, "used_pct": 70.5, "reset_at": "2026-01-01T00:00:00Z"},
            headers=[
                ("set-cookie", "session=new; Path=/; HttpOnly"),
                ("set-cookie", "extra=2; Path=/"),
            ],
        )

    with make_client(handler) as client:
        result = fetch_tokenharbor(client, cookie_file)

    assert result == {
        "pass_pct": 25,
        "free_pct": 70.5,
        "resets_at": "2026-01-01T00:00:00Z",
    }
    lines = cookie_file.read_text(encoding="utf-8").splitlines()
    assert lines == ["session=new; theme=dark; extra=2", "TestAgent/1.0"]
    assert cookie_file.stat().st_mode & 0o777 == 0o600


def test_fetch_tokenharbor_uses_default_user_agent_and_single_line(tmp_path):
    cookie_file = tmp_path / "th.cookies"
    cookie_file.write_text("session=abc\n", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["user-agent"] == "Mozilla/5.0"
        return httpx.Response(200, json={"plan_used_pct": 1, "used_pct": 2, "reset_at": "X"})

    with make_client(handler) as client:
        result = fetch_tokenharbor(client, cookie_file)

    assert result["pass_pct"] == 1
    assert cookie_file.read_text(encoding="utf-8") == "session=abc\n"


def test_fetch_tokenharbor_error_leaves_cookie_file_untouched(tmp_path):
    cookie_file = tmp_path / "th.cookies"
    original = "session=old\nTestAgent/1.0\n"
    cookie_file.write_text(original, encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    with make_client(handler) as client, pytest.raises(ProviderError):
        fetch_tokenharbor(client, cookie_file)

    assert cookie_file.read_text(encoding="utf-8") == original


def test_fetch_tokenharbor_missing_file(tmp_path):
    with make_client(lambda _request: httpx.Response(200)) as client, pytest.raises(ProviderError):
        fetch_tokenharbor(client, tmp_path / "missing.cookies")
