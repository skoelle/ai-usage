# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.
"""Environment-based settings."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    value = env.get(name, "").strip()
    return int(value) if value else default


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    value = env.get(name, "").strip()
    return float(value) if value else default


@dataclass(frozen=True)
class Settings:
    merge_key: str = ""
    openrouter_key: str = ""
    opencode_key: str = ""
    poll_interval_seconds: int = 300
    request_timeout_seconds: float = 10.0
    data_dir: Path = Path("/app/data")
    tokenharbor_cookie_file: Path | None = None

    def tokenharbor_cookie_path(self) -> Path:
        return self.tokenharbor_cookie_file or self.data_dir / "th.cookies"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env
        data_dir = Path(source.get("DATA_DIR", "").strip() or cls.data_dir)
        cookie_file = source.get("TOKENHARBOR_COOKIE_FILE", "").strip()
        return cls(
            merge_key=source.get("MERGE_MGMT_KEY", "").strip(),
            openrouter_key=source.get("OPENROUTER_MGMT_KEY", "").strip(),
            opencode_key=source.get("OPENCODE_GO_KEY", "").strip(),
            poll_interval_seconds=_env_int(source, "POLL_INTERVAL_SECONDS", 300),
            request_timeout_seconds=_env_float(source, "REQUEST_TIMEOUT_SECONDS", 10.0),
            data_dir=data_dir,
            tokenharbor_cookie_file=Path(cookie_file) if cookie_file else None,
        )
