# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.

import json
from pathlib import Path

import httpx
import pytest

from app.providers import ProviderError, fetch_merge, fetch_opencode, fetch_openrouter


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
