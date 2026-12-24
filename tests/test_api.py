# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.service import UsageService


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.url.host == "api-gateway.merge.dev":
        if path == "/v1/credits":
            return httpx.Response(200, json={"balance_usd": 12.5})
        if path == "/v1/keys":
            return httpx.Response(200, json={"data": [{"usage_monthly": 3.25}]})
    if request.url.host == "openrouter.ai":
        if path == "/api/v1/credits":
            return httpx.Response(200, json={"data": {"total_credits": 20, "total_usage": 6.5}})
        if path == "/api/v1/keys":
            return httpx.Response(200, json={"data": [{"usage_monthly": 2.0}]})
    return httpx.Response(404)


def test_api_usage_and_index(tmp_path):
    settings = Settings(
        merge_key="merge-key",
        openrouter_key="openrouter-key",
        opencode_key="",
        poll_interval_seconds=3600,
        data_dir=tmp_path,
    )
    service = UsageService(
        settings,
        lambda: httpx.Client(transport=httpx.MockTransport(_handler)),
    )
    service.refresh()
    app = create_app(settings, service)

    with TestClient(app) as client:
        response = client.get("/api/usage")
        assert response.status_code == 200
        body = response.json()
        assert body["updated_at"] is not None
        assert body["poll_interval_seconds"] == 3600
        assert body["providers"]["merge"] == {
            "configured": True,
            "status": "ok",
            "error": None,
            "checked_at": body["providers"]["merge"]["checked_at"],
            "updated_at": body["providers"]["merge"]["updated_at"],
            "balance_usd": 12.5,
            "usage_monthly": 3.25,
        }
        assert body["providers"]["openrouter"]["balance"] == 13.5
        assert body["providers"]["openrouter"]["usage_monthly"] == 2.0
        assert body["providers"]["opencode"]["status"] == "not_configured"

        assert client.get("/api/health").json() == {"status": "ok", "service": "ai-usage"}
        index = client.get("/")
        assert index.status_code == 200
        assert "AI Usage" in index.text


def test_provider_error_is_reported(tmp_path):
    settings = Settings(merge_key="bad-key", data_dir=tmp_path)

    def failing(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="upstream down")

    service = UsageService(
        settings,
        lambda: httpx.Client(transport=httpx.MockTransport(failing)),
    )
    service.refresh()
    snapshot = service.snapshot()

    merge = snapshot["providers"]["merge"]
    assert merge["configured"] is True
    assert merge["status"] == "error"
    assert "HTTPStatusError" in merge["error"]
    assert merge["updated_at"] is None
    assert snapshot["providers"]["openrouter"]["status"] == "not_configured"
