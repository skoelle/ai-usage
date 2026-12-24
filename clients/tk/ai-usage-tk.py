#!/usr/bin/env python3
# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.
"""Standalone Tk desktop client for an ai-usage API (Python 3.9+)."""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_API_URL = "http://127.0.0.1:8091"
CLIENT_USER_AGENT = "ai-usage-tk/0.2.0"
REQUEST_TIMEOUT = 10.0
REFRESH_MS = 30_000
PROVIDER_NAMES = ("merge", "openrouter", "opencode", "tokenharbor")
_ISO_FRACTION_RE = re.compile(r"\.(\d+)")


class ConfigError(Exception):
    pass


class ApiError(Exception):
    pass


def normalize_api_url(value):
    url = (value or "").strip().rstrip("/")
    if not url:
        raise ConfigError("API URL is empty")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError(f"invalid API URL: {value!r}")
    if parsed.query or parsed.fragment:
        raise ConfigError(f"API URL must not contain query or fragment: {value!r}")
    return url


def default_config_path(env=None):
    env = os.environ if env is None else env
    home = env.get("HOME") or str(Path.home())
    return Path(home) / ".config" / "ai-usage" / "tk.json"


def resolve_api_url(cli_value=None, env=None, config_path=None):
    env = os.environ if env is None else env
    if cli_value:
        return normalize_api_url(cli_value)
    env_value = env.get("AI_USAGE_API_URL", "").strip()
    if env_value:
        return normalize_api_url(env_value)
    path = Path(config_path) if config_path is not None else default_config_path(env)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigError(f"cannot read config {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(f"config {path} must contain a JSON object")
        value = data.get("api_url")
        if value is not None and not isinstance(value, str):
            raise ConfigError(f"api_url in {path} must be a string")
        if isinstance(value, str) and value.strip():
            return normalize_api_url(value)
    return DEFAULT_API_URL


def fetch_usage(api_url, timeout=REQUEST_TIMEOUT):
    url = api_url.rstrip("/") + "/api/usage"
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": CLIENT_USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise ApiError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise ApiError(str(exc) or type(exc).__name__) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("providers"), dict):
        raise ApiError("unexpected API response")
    return payload


def parse_iso(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty timestamp")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = _ISO_FRACTION_RE.sub(lambda match: "." + (match.group(1) + "000000")[:6], text, count=1)
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def countdown(value, now=None):
    try:
        target = parse_iso(value)
    except (TypeError, ValueError):
        return "?"
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    seconds = int((target - current.astimezone(timezone.utc)).total_seconds())
    if seconds <= 0:
        return "expired"
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    return f"{days}d {hours}h" if days else f"{hours}h {minutes}m"


def format_money(value):
    if value is None:
        return "-"
    try:
        return f"${float(value):.2f}"
    except (TypeError, ValueError):
        return "-"


def usage_text(value):
    text = format_money(value)
    return "-" if text == "-" else f"{text} used\nthis month"


def percent_int(value):
    try:
        return round(float(value))
    except (TypeError, ValueError):
        return None


def percent_label(value):
    percent = percent_int(value)
    return "n/a" if percent is None else f"{percent:>3}%"


def clamp_percent(value):
    percent = percent_int(value)
    if percent is None:
        return 0
    return max(0, min(100, percent))


def bar_level(value):
    percent = percent_int(value)
    if percent is None:
        return "ok"
    if percent >= 100:
        return "err"
    if percent >= 80:
        return "warn"
    return "ok"


def short_error(value, limit=46):
    text = " ".join(str(value or "error").split())
    return text if len(text) <= limit else text[: limit - 1] + "..."


def run_ui(api_url, refresh_ms=REFRESH_MS, timeout=REQUEST_TIMEOUT):
    import tkinter as tk

    bg, fg, dim, err, ok, warn, track = (
        "#111418",
        "#e8e8e8",
        "#8a8f98",
        "#e5534b",
        "#3fb950",
        "#e3a008",
        "#2a2f36",
    )
    colors = {"ok": ok, "warn": warn, "err": err}
    bar_w, bar_h = 220, 12

    root = tk.Tk()
    root.title("AI Usage")
    root.configure(bg=bg)
    root.geometry("640x340")
    root.bind("q", lambda _event: root.destroy())
    for column in (0, 1):
        root.columnconfigure(column, weight=1, uniform="cols")
    root.rowconfigure(0, weight=1)

    def label(
        parent,
        text="",
        size=10,
        color=fg,
        bold=False,
        family="DejaVu Sans Mono",
        side=None,
        **pack_args,
    ):
        widget = tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=color,
            justify="left",
            font=(family, size, "bold") if bold else (family, size),
        )
        if side:
            widget.pack(side=side, **pack_args)
        else:
            widget.pack(anchor="w", **pack_args)
        return widget

    def make_bar(parent):
        canvas = tk.Canvas(parent, width=bar_w, height=bar_h, bg=track, highlightthickness=0)
        canvas.pack(anchor="w")
        return canvas, canvas.create_rectangle(0, 0, 0, bar_h, width=0, fill=ok)

    def block(parent, pady=(4, 0)):
        frame = tk.Frame(parent, bg=bg)
        frame.pack(anchor="w", pady=pady)
        title = label(frame, "", 10, fg)
        canvas, rect = make_bar(frame)
        sub = label(frame, "", 8, dim)
        return title, canvas, rect, sub

    def set_bar(blk, value):
        canvas, rect = blk[1], blk[2]
        canvas.itemconfig(rect, fill=colors[bar_level(value)])
        canvas.coords(rect, 0, 0, bar_w * clamp_percent(value) / 100, bar_h)

    def money_panel(parent, title, pady=(0, 0)):
        label(parent, title, 11, dim, family="DejaVu Sans", pady=pady)
        row = tk.Frame(parent, bg=bg)
        row.pack(anchor="w")
        big = label(row, "...", 22, fg, True, "DejaVu Sans", side="left")
        small = label(row, "", 9, dim, side="left", padx=(10, 0))
        return big, small

    def column(column_index):
        frame = tk.Frame(root, bg=bg)
        frame.grid(column=column_index, row=0, sticky="nw", padx=10, pady=8)
        return frame

    left = column(0)
    right = column(1)

    m_big, m_small = money_panel(left, "Merge Gateway")
    r_big, r_small = money_panel(left, "OpenRouter", (4, 0))

    label(left, "Token Harbor", 11, dim, family="DejaVu Sans", pady=(8, 0))
    th_pass = block(left, (2, 0))
    th_free = block(left, (4, 0))

    label(right, "OpenCode Go", 11, dim, family="DejaVu Sans")
    bars = {}
    for name, title in (("rolling", "5h"), ("weekly", "week"), ("monthly", "month")):
        bars[name] = (title, block(right, (6, 0)))
    status_label = tk.Label(root, text="", bg=bg, fg=dim, anchor="w", font=("DejaVu Sans", 8))
    status_label.grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 6))

    def apply_money(big, small, provider, balance_key):
        provider = provider if isinstance(provider, dict) else {}
        status = provider.get("status", "not_configured")
        if status == "pending":
            big.config(text="...", fg=fg)
            small.config(text="loading", fg=dim)
            return
        if status == "not_configured":
            big.config(text="n/a", fg=dim)
            small.config(text="not configured", fg=dim)
            return
        if status == "error":
            message = short_error(provider.get("error"))
            if provider.get(balance_key) is not None:
                big.config(text=format_money(provider.get(balance_key)), fg=dim)
                small.config(text=f"stale - {message}", fg=err)
            else:
                big.config(text="error", fg=err)
                small.config(text=message, fg=err)
            return
        big.config(text=format_money(provider.get(balance_key)), fg=fg)
        small.config(text=usage_text(provider.get("usage_monthly")), fg=dim)

    def apply_tokenharbor(provider):
        provider = provider if isinstance(provider, dict) else {}
        status = provider.get("status", "not_configured")
        if status == "ok":
            set_bar(th_pass, provider.get("pass_pct"))
            set_bar(th_free, provider.get("free_pct"))
            th_pass[0].config(text=f"Agent Pass {percent_label(provider.get('pass_pct'))}", fg=fg)
            th_free[0].config(text=f"Free model {percent_label(provider.get('free_pct'))}", fg=fg)
            th_pass[3].config(text=f"Reset in {countdown(provider.get('resets_at'))}", fg=dim)
            th_free[3].config(text="", fg=dim)
            return
        set_bar(th_pass, 0)
        set_bar(th_free, 0)
        th_pass[0].config(text="Agent Pass n/a", fg=dim)
        th_free[0].config(text="Free model n/a", fg=dim)
        if status == "pending":
            th_pass[3].config(text="loading", fg=dim)
        elif status == "not_configured":
            th_pass[3].config(text="not configured", fg=dim)
        else:
            th_pass[3].config(text=f"error: {short_error(provider.get('error'), 34)}", fg=err)
        th_free[3].config(text="", fg=dim)

    def apply_opencode(provider):
        provider = provider if isinstance(provider, dict) else {}
        status = provider.get("status", "not_configured")
        if status != "ok":
            if status == "pending":
                message, color = "loading", dim
            elif status == "not_configured":
                message, color = "not configured", dim
            else:
                message = f"error: {short_error(provider.get('error'), 34)}"
                color = err
            for title, blk in bars.values():
                set_bar(blk, 0)
                blk[0].config(text=f"{title} n/a", fg=dim)
                blk[3].config(text=message, fg=color)
            return
        for name, (title, blk) in bars.items():
            quota = provider.get(name)
            quota = quota if isinstance(quota, dict) else {}
            percent = quota.get("percent")
            quota_status = quota.get("status") or "?"
            set_bar(blk, percent)
            blk[0].config(text=f"{title:<5} {percent_label(percent)} ({quota_status})", fg=fg)
            blk[3].config(text=f"Reset in {countdown(quota.get('resets_at'))}", fg=dim)

    def apply_snapshot(snapshot):
        providers = snapshot.get("providers") if isinstance(snapshot, dict) else {}
        providers = providers if isinstance(providers, dict) else {}
        apply_money(m_big, m_small, providers.get("merge"), "balance_usd")
        apply_money(r_big, r_small, providers.get("openrouter"), "balance")
        apply_tokenharbor(providers.get("tokenharbor"))
        apply_opencode(providers.get("opencode"))
        status_label.config(text=time.strftime("updated %H:%M"), fg=dim)

    def apply_error(exc):
        status_label.config(text=f"API error: {short_error(exc, 80)}", fg=err)

    updates = queue.Queue()

    def request_refresh():
        def work():
            try:
                snapshot = fetch_usage(api_url, timeout=timeout)
            except Exception as exc:
                updates.put((apply_error, exc))
            else:
                updates.put((apply_snapshot, snapshot))

        threading.Thread(target=work, daemon=True).start()
        root.after(refresh_ms, request_refresh)

    def drain_updates():
        while True:
            try:
                handler, argument = updates.get_nowait()
            except queue.Empty:
                break
            handler(argument)
        root.after(100, drain_updates)

    initial = {"providers": {name: {"status": "pending"} for name in PROVIDER_NAMES}}
    apply_snapshot(initial)
    status_label.config(text="loading...", fg=dim)
    request_refresh()
    root.after(100, drain_updates)
    root.mainloop()


def build_parser():
    parser = argparse.ArgumentParser(description="Tk desktop client for an ai-usage API")
    parser.add_argument(
        "--api-url",
        help="base URL of the ai-usage service (overrides env and config)",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        api_url = resolve_api_url(args.api_url)
    except ConfigError as exc:
        print(f"ai-usage-tk: {exc}", file=sys.stderr)
        return 2
    run_ui(api_url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
