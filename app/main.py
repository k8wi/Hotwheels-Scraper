"""FastAPI web application for Hot Wheels Stock Monitor."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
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
SESSION_COOKIE_NAME = "hw_session"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


class MarkSeenRequest(BaseModel):
    event_ids: list[int] | None = None


def _tokens_match(candidate: str | None, expected: str) -> bool:
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.strip(), expected.strip())


def _signing_key(cfg: Config) -> bytes:
    seed = cfg.access_token or cfg.supabase_service_role_key or "hotwheels-dev-fallback"
    return hashlib.sha256(f"hw-session:{seed}".encode("utf-8")).digest()


def _sign_session(user_id: str, username: str, key: bytes) -> str:
    payload_bytes = json.dumps({"uid": user_id, "username": username}, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def _verify_session(cookie_val: str | None, key: bytes) -> dict[str, str] | None:
    if not cookie_val or "." not in cookie_val:
        return None
    payload_b64, sig = cookie_val.rsplit(".", 1)
    expected_sig = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if isinstance(data, dict) and data.get("uid") and data.get("username"):
            return {"uid": str(data["uid"]), "username": str(data["username"])}
    except Exception:  # noqa: BLE001
        return None
    return None


def create_app(
    config: Config | None = None,
    db: SupabaseDB | None = None,
    refresh_manager: RefreshManager | None = None,
) -> FastAPI:
    cfg = config or load_config()
    database = db or SupabaseDB(cfg.supabase_url, cfg.supabase_service_role_key)
    manager = refresh_manager or RefreshManager(cfg, database)
    signing_key = _signing_key(cfg)

    app = FastAPI(title="Hot Wheels Stock Monitor", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    app.state.config = cfg
    app.state.db = database
    app.state.refresh_manager = manager

    def get_current_user(request: Request) -> dict[str, str] | None:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            bearer = auth_header[7:].strip()
            if cfg.access_token and _tokens_match(bearer, cfg.access_token):
                return {"uid": "api-token", "username": "api"}
        return _verify_session(request.cookies.get(SESSION_COOKIE_NAME), signing_key)

    def require_auth(request: Request) -> dict[str, str]:
        user = get_current_user(request)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        return user

    @app.exception_handler(DatabaseError)
    def handle_db_error(_request: Request, exc: DatabaseError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        user = get_current_user(request)
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "authenticated": user is not None,
                "username": user["username"] if user else "",
                "login_error": "",
                "enabled_sites": cfg.enabled_sites,
                "pincode": cfg.pincode,
            },
        )

    @app.post("/auth/login", response_model=None)
    def login(
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
    ) -> Response:
        clean_username = username.strip()
        user = database.get_user_by_username(clean_username) if clean_username else None
        if not user or not hmac.compare_digest(password, str(user.get("password") or "")):
            return templates.TemplateResponse(
                request=request,
                name="index.html",
                status_code=status.HTTP_401_UNAUTHORIZED,
                context={
                    "authenticated": False,
                    "username": clean_username,
                    "login_error": "Invalid username or password.",
                    "enabled_sites": cfg.enabled_sites,
                    "pincode": cfg.pincode,
                },
            )

        token_cookie = _sign_session(str(user["id"]), str(user["username"]), signing_key)
        resp = RedirectResponse(url="/", status_code=303)
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token_cookie,
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )
        return resp

    @app.post("/auth/logout")
    def logout() -> RedirectResponse:
        resp = RedirectResponse(url="/", status_code=303)
        resp.delete_cookie(SESSION_COOKIE_NAME)
        return resp

    @app.post("/refresh", dependencies=[Depends(require_auth)])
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

    @app.get("/status/{run_id}", dependencies=[Depends(require_auth)])
    def refresh_status(run_id: int) -> dict[str, Any]:
        run_data = manager.get_status(run_id)
        if run_data is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        return run_data

    @app.get("/results", dependencies=[Depends(require_auth)])
    def results() -> dict[str, Any]:
        return database.get_results()

    @app.post("/events/mark-seen", dependencies=[Depends(require_auth)])
    def mark_seen(body: MarkSeenRequest | None = None) -> dict[str, str]:
        database.mark_events_seen(body.event_ids if body else None)
        return {"status": "ok"}

    return app


app = create_app()
