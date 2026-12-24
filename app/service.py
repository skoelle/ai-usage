# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.
"""Background polling and in-memory usage snapshot."""

import copy
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import httpx

from .config import Settings
from .providers import (
    ProviderError,
    fetch_merge,
    fetch_opencode,
    fetch_openrouter,
    fetch_tokenharbor,
)

PROVIDERS = ("merge", "openrouter", "opencode", "tokenharbor")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class UsageService:
    def __init__(
        self,
        settings: Settings,
        client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        self.settings = settings
        self.client_factory = client_factory or (
            lambda: httpx.Client(timeout=settings.request_timeout_seconds, follow_redirects=True)
        )
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._updated_at: str | None = None
        self._providers: dict[str, dict[str, Any]] = {
            name: self._initial_state(self._configured(name)) for name in PROVIDERS
        }

    def _configured(self, name: str) -> bool:
        if name == "tokenharbor":
            path = self.settings.tokenharbor_cookie_path()
            try:
                return path.is_file() and bool(
                    path.read_text(encoding="utf-8").splitlines()[0].strip()
                )
            except (OSError, IndexError):
                return False
        keys = {
            "merge": self.settings.merge_key,
            "openrouter": self.settings.openrouter_key,
            "opencode": self.settings.opencode_key,
        }
        return bool(keys[name])

    @staticmethod
    def _initial_state(configured: bool) -> dict[str, Any]:
        return {
            "configured": configured,
            "status": "pending" if configured else "not_configured",
            "error": None,
            "checked_at": None,
            "updated_at": None,
        }

    def _fetch(self, name: str, client: httpx.Client) -> dict[str, Any]:
        if name == "merge":
            return fetch_merge(client, self.settings.merge_key)
        if name == "openrouter":
            baseline = self.settings.data_dir / "or_baseline.json"
            return fetch_openrouter(client, self.settings.openrouter_key, baseline)
        if name == "opencode":
            return fetch_opencode(client, self.settings.opencode_key)
        if name == "tokenharbor":
            return fetch_tokenharbor(client, self.settings.tokenharbor_cookie_path())
        raise ProviderError(f"unknown provider {name}")

    def refresh(self) -> None:
        def work(name: str) -> tuple[str, str, dict[str, Any] | Exception]:
            if not self._configured(name):
                return name, _now(), ProviderError("not configured")
            try:
                with self.client_factory() as client:
                    return name, _now(), self._fetch(name, client)
            except Exception as exc:
                return name, _now(), exc

        results = []
        with ThreadPoolExecutor(max_workers=len(PROVIDERS)) as pool:
            results = list(pool.map(work, PROVIDERS))

        with self._lock:
            for name, checked_at, result in results:
                previous = self._providers[name]
                if not self._configured(name):
                    self._providers[name] = self._initial_state(False)
                    continue
                if isinstance(result, Exception):
                    previous.update(
                        {
                            "configured": True,
                            "status": "error",
                            "error": str(result) or type(result).__name__,
                            "checked_at": checked_at,
                        }
                    )
                else:
                    previous.update(
                        {
                            "configured": True,
                            "status": "ok",
                            "error": None,
                            "checked_at": checked_at,
                            "updated_at": checked_at,
                            **result,
                        }
                    )
            self._updated_at = _now()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "updated_at": self._updated_at,
                "poll_interval_seconds": self.settings.poll_interval_seconds,
                "providers": copy.deepcopy(self._providers),
            }

    def _run(self) -> None:
        while not self._stop.is_set():
            self.refresh()
            self._stop.wait(self.settings.poll_interval_seconds)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ai-usage-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
