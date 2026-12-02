"""FastAPI integration tests using an in-memory fake Supabase DB."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app


class FakeDB:
    """Minimal in-memory stand-in for SupabaseDB."""

    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {
            "k8wi": {
                "id": "11111111-2222-3333-4444-555555555555",
                "username": "k8wi",
                "password": "my-db-password",
            }
        }
        self.runs: dict[int, dict[str, Any]] = {}
        self.next_run_id = 1
        self.marked_ids: list[int] | None = None
        self.mark_all_called = False

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        return self.users.get(username)

    def get_latest_run(self) -> dict[str, Any] | None:
        if not self.runs:
            return None
        return self.runs[max(self.runs)]

    def create_run(self, summary: dict[str, Any]) -> dict[str, Any]:
        rid = self.next_run_id
        self.next_run_id += 1
        row = {"id": rid, "status": "running", "summary": summary, "started_at": "2026-12-02T15:00:00Z"}
        self.runs[rid] = row
        return row

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        return self.runs.get(run_id)

    def update_run(self, run_id: int, **kwargs: Any) -> None:
        if run_id in self.runs:
            self.runs[run_id].update({k: v for k, v in kwargs.items() if v is not None})

    def list_castings(self) -> list[Any]:
        return []

    def get_results(self) -> dict[str, Any]:
        return {
            "latest_run": self.get_latest_run(),
            "events": [
                {
                    "id": 10,
                    "kind": "NEW",
                    "seen": False,
                    "products": {
                        "id": 1,
                        "site": "firstcry",
                        "product_id": "101",
                        "name": "Hot Wheels Porsche 911 GT3",
                        "url": "https://www.firstcry.com/p/101",
                        "price": 179,
                        "image_url": "https://cdn.fcglcdn.com/101.webp",
                        "in_stock": True,
                        "tier": 1,
                    },
                }
            ],
            "products": [],
            "site_statuses": [],
        }

    def mark_events_seen(self, event_ids: list[int] | None = None) -> None:
        if event_ids:
            self.marked_ids = event_ids
        else:
            self.mark_all_called = True


def _make_client() -> tuple[TestClient, FakeDB]:
    cfg = Config(
        supabase_url="https://example.supabase.co",
        supabase_service_role_key="service-key",
        access_token="secret-token",
        search_query="hot wheels",
        pincode="560043",
        enabled_sites=["firstcry"],
        headless=True,
        alert_on_price_drop=False,
        car_only_filter=True,
        max_pages=1,
        refresh_cooldown_seconds=60,
        site_timeout_seconds=30,
        telegram_bot_token="",
        telegram_chat_id="",
    )
    fake_db = FakeDB()
    app = create_app(config=cfg, db=fake_db)  # type: ignore[arg-type]
    return TestClient(app), fake_db


def test_health_is_public_and_protected_routes_require_auth() -> None:
    client, _ = _make_client()
    assert client.get("/health").status_code == 200
    assert client.get("/results").status_code == 401
    assert client.post("/refresh").status_code == 401


def test_bearer_auth_results_and_mark_seen() -> None:
    client, fake_db = _make_client()
    headers = {"Authorization": "Bearer secret-token"}

    res = client.get("/results", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["events"][0]["products"]["image_url"] == "https://cdn.fcglcdn.com/101.webp"

    seen = client.post("/events/mark-seen", headers=headers, json={"event_ids": [10]})
    assert seen.status_code == 200
    assert fake_db.marked_ids == [10]


def test_username_password_login_sets_signed_cookie() -> None:
    client, _ = _make_client()
    home_anon = client.get("/")
    assert home_anon.status_code == 200
    assert "Sign in with your username and password" in home_anon.text

    login_bad = client.post("/auth/login", data={"username": "k8wi", "password": "wrong"})
    assert login_bad.status_code == 401
    assert "Invalid username or password." in login_bad.text

    login_ok = client.post(
        "/auth/login",
        data={"username": "k8wi", "password": "my-db-password"},
        follow_redirects=False,
    )
    assert login_ok.status_code == 303
    assert "hw_session" in login_ok.cookies

    dash = client.get("/", cookies=login_ok.cookies)
    assert dash.status_code == 200
    assert "k8wi" in dash.text

    res = client.get("/results", cookies=login_ok.cookies)
    assert res.status_code == 200
