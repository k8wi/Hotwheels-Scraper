"""FastAPI web application for Hot Wheels Stock Monitor."""

from __future__ import annotations

import hmac
import logging
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.config import Config, load_config
from app.db import DatabaseError, SupabaseDB
from app.jobs import RateLimitError, RefreshManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
AUTH_COOKIE_NAME = "hw_access_token"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


class MarkSeenRequest(BaseModel):
    event_ids: list[int] | None = None


def _tokens_match(candidate: str | None, expected: str) -> bool:
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.strip(), expected.strip())


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.cookies.get(AUTH_COOKIE_NAME)


def create_app(
    config: Config | None = None,
    db: SupabaseDB | None = None,
    refresh_manager: RefreshManager | None = None,
) -> FastAPI:
    cfg = config or load_config()
    database = db or SupabaseDB(cfg.supabase_url, cfg.supabase_service_role_key)
    manager = refresh_manager or RefreshManager(cfg, database)

    app = FastAPI(title="Hot Wheels Stock Monitor", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    app.state.config = cfg
    app.state.db = database
    app.state.refresh_manager = manager

    def require_token(request: Request) -> None:
        if not cfg.access_token:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="ACCESS_TOKEN is not configured on the server.",
            )
        token = _extract_token(request)
        if not _tokens_match(token, cfg.access_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing access token.",
            )

    @app.exception_handler(DatabaseError)
    def handle_db_error(_request: Request, exc: DatabaseError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        token = _extract_token(request)
        authenticated = bool(cfg.access_token) and _tokens_match(token, cfg.access_token)
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "authenticated": authenticated,
                "enabled_sites": cfg.enabled_sites,
                "pincode": cfg.pincode,
            },
        )

    @app.post("/auth/login")
    def login(token: str = Form(...)) -> RedirectResponse:
        if not _tokens_match(token, cfg.access_token):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token.")
        resp = RedirectResponse(url="/", status_code=303)
        resp.set_cookie(
            key=AUTH_COOKIE_NAME,
            value=cfg.access_token,
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )
        return resp

    @app.post("/auth/logout")
    def logout() -> RedirectResponse:
        resp = RedirectResponse(url="/", status_code=303)
        resp.delete_cookie(AUTH_COOKIE_NAME)
        return resp

    @app.post("/refresh", dependencies=[Depends(require_token)])
    def trigger_refresh() -> JSONResponse:
        try:
            run_id, already_running = manager.start_refresh()
        except RateLimitError as exc:
            return JSONResponse(
                status_code=429,
                content={"detail": str(exc), "retry_after": exc.retry_after},
            )
        return JSONResponse(
            status_code=200 if already_running else 202,
            content={"run_id": run_id, "already_running": already_running},
        )

    @app.get("/status/{run_id}", dependencies=[Depends(require_token)])
    def refresh_status(run_id: int) -> dict[str, Any]:
        run_data = manager.get_status(run_id)
        if run_data is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        return run_data

    @app.get("/results", dependencies=[Depends(require_token)])
    def results() -> dict[str, Any]:
        return database.get_results()

    @app.post("/events/mark-seen", dependencies=[Depends(require_token)])
    def mark_seen(body: MarkSeenRequest | None = None) -> dict[str, str]:
        database.mark_events_seen(body.event_ids if body else None)
        return {"status": "ok"}

    return app


app = create_app()
