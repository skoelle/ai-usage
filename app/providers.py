# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.
"""Upstream provider fetchers."""

import json
import os
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "ai-usage/1.0 (curl-compatible)"
MERGE_BASE = "https://api-gateway.merge.dev"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"
OPENCODE_USAGE_URL = "https://opencode.ai/zen/go/v1/usage"
TOKENHARBOR_URL = "https://tokenharbor.ai/api/me/free-tier"
TOKENHARBOR_UA = "Mozilla/5.0"


class ProviderError(Exception):
    pass


def _get_json(client: httpx.Client, url: str, key: str) -> Any:
    try:
        response = client.get(
            url,
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(f"{type(exc).__name__}: {exc}") from exc


def _monthly_sum(client: httpx.Client, url: str, key: str) -> float | None:
    try:
        payload = _get_json(client, url, key)
        keys = payload.get("data", []) if isinstance(payload, dict) else []
        values = [
            float(item["usage_monthly"])
            for item in keys
            if isinstance(item, dict) and item.get("usage_monthly") is not None
        ]
    except (ProviderError, TypeError, ValueError):
        return None
    return sum(values) if values else None


def _float_or_none(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def fetch_merge(client: httpx.Client, key: str) -> dict[str, Any]:
    payload = _get_json(client, f"{MERGE_BASE}/v1/credits", key)
    if not isinstance(payload, dict):
        raise ProviderError("unexpected Merge credits response")
    usage_monthly = _monthly_sum(client, f"{MERGE_BASE}/v1/keys", key)
    return {
        "balance_usd": _float_or_none(payload.get("balance_usd")),
        "usage_monthly": usage_monthly,
    }


def _baseline_usage(path: Path, total_usage: float) -> float:
    month = datetime.now(UTC).strftime("%Y-%m")
    try:
        baseline = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(baseline, dict):
            baseline = {}
    except (OSError, ValueError):
        baseline = {}
    if baseline.get("month") != month:
        baseline = {"month": month, "usage": total_usage}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(baseline), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    try:
        return max(0.0, total_usage - float(baseline["usage"]))
    except (KeyError, TypeError, ValueError):
        return max(0.0, total_usage)


def fetch_openrouter(client: httpx.Client, key: str, baseline_path: Path) -> dict[str, Any]:
    payload = _get_json(client, f"{OPENROUTER_BASE}/credits", key)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ProviderError("unexpected OpenRouter credits response")
    try:
        credits = float(data["total_credits"])
        usage = float(data["total_usage"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError("unexpected OpenRouter credit values") from exc
    usage_monthly = _monthly_sum(client, f"{OPENROUTER_BASE}/keys", key)
    if usage_monthly is None:
        usage_monthly = _baseline_usage(baseline_path, usage)
    return {"balance": credits - usage, "usage_monthly": usage_monthly}


def _normalize_quota(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"percent": 0, "status": "unknown", "resets_at": None}
    percent = _float_or_none(entry.get("percent"))
    return {
        "percent": round(percent or 0),
        "status": str(entry.get("status", "unknown")),
        "resets_at": entry.get("resetsAt") or entry.get("resets_at"),
    }


def fetch_opencode(client: httpx.Client, key: str) -> dict[str, Any]:
    payload = _get_json(client, OPENCODE_USAGE_URL, key)
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        raise ProviderError("unexpected OpenCode usage response")
    return {
        "rolling": _normalize_quota(usage.get("rolling")),
        "weekly": _normalize_quota(usage.get("weekly")),
        "monthly": _normalize_quota(usage.get("monthly")),
    }


def _cookie_jar(line: str) -> dict[str, str]:
    jar: dict[str, str] = {}
    for part in line.split("; "):
        if "=" in part:
            key, value = part.split("=", 1)
            jar[key.strip()] = value.strip()
    return jar


def fetch_tokenharbor(client: httpx.Client, cookie_file: Path) -> dict[str, Any]:
    try:
        lines = cookie_file.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ProviderError(f"cannot read cookie file: {exc}") from exc
    if not lines or not lines[0].strip():
        raise ProviderError("cookie file is empty")
    user_agent = lines[1].strip() if len(lines) > 1 and lines[1].strip() else TOKENHARBOR_UA
    jar = _cookie_jar(lines[0])
    if not jar:
        raise ProviderError("cookie file contains no cookies")
    try:
        response = client.get(
            TOKENHARBOR_URL,
            headers={
                "Cookie": "; ".join(f"{key}={value}" for key, value in jar.items()),
                "User-Agent": user_agent,
                "Accept": "*/*",
                "Referer": "https://tokenharbor.ai/dashboard",
            },
        )
        response.raise_for_status()
        raw = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(f"{type(exc).__name__}: {exc}") from exc
    try:
        result = {
            "pass_pct": raw["plan_used_pct"],
            "free_pct": raw["used_pct"],
            "resets_at": raw["reset_at"],
        }
    except (KeyError, TypeError) as exc:
        raise ProviderError("unexpected TokenHarbor response") from exc
    for header in response.headers.get_list("set-cookie"):
        cookie = SimpleCookie()
        try:
            cookie.load(header)
        except Exception:
            continue
        for key, morsel in cookie.items():
            jar[key] = morsel.value
    lines[0] = "; ".join(f"{key}={value}" for key, value in jar.items())
    cookie_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cookie_file.with_name(cookie_file.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, cookie_file)
    return result
