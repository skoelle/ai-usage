# Copyright (c) 2026 Stefan Koelle (https://stefankoelle.de)
# Licensed under the MIT License. See LICENSE file in the project root for details.
"""FastAPI application factory."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .config import Settings
from .service import UsageService

STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None, service: UsageService | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    usage_service = service or UsageService(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        usage_service.start()
        yield
        usage_service.stop()

    app = FastAPI(title="AI Usage", version="0.2.0", lifespan=lifespan)
    app.state.usage_service = usage_service

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon_svg() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon_ico() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.ico", media_type="image/x-icon")

    @app.get("/apple-touch-icon.png", include_in_schema=False)
    def apple_touch_icon() -> FileResponse:
        return FileResponse(STATIC_DIR / "apple-touch-icon.png", media_type="image/png")

    @app.get("/api/usage")
    def usage() -> dict:
        return usage_service.snapshot()

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "service": "ai-usage"}

    return app


def app_factory() -> FastAPI:
    return create_app()
