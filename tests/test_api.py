"""FastAPI integration tests using an in-memory fake Supabase DB."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app


class FakeDB:
    """Minimal in-memory stand-in for SupabaseDB with multi-user address isolation."""

    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {
            "k8wi": {
                "id": "11111111-1111-1111-1111-111111111111",
                "username": "k8wi",
                "password": "pw1",
            },
            "other": {
                "id": "22222222-2222-2222-2222-222222222222",
                "username": "other",
                "password": "pw2",
            },
        }
        self.addresses: dict[str, dict[str, Any]] = {
            "aaaa1111-1111-1111-1111-111111111111": {
                "id": "aaaa1111-1111-1111-1111-111111111111",
                "user_id": "11111111-1111-1111-1111-111111111111",
                "label": "Home",
                "pincode": "560043",
                "address_line": None,
                "is_default": True,
            },
            "bbbb2222-2222-2222-2222-222222222222": {
                "id": "bbbb2222-2222-2222-2222-222222222222",
                "user_id": "22222222-2222-2222-2222-222222222222",
                "label": "Other Home",
                "pincode": "400001",
                "address_line": None,
                "is_default": True,
            },
        }
        self.runs: dict[int, dict[str, Any]] = {}
        self.next_run_id = 1
        self.next_addr_num = 3
        self.marked_calls: list[tuple[str, list[int] | None]] = []

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        return self.users.get(username)

    def list_addresses(self, user_id: str) -> list[dict[str, Any]]:
        return [a for a in self.addresses.values() if a["user_id"] == user_id]

    def get_address(self, address_id: str) -> dict[str, Any] | None:
        return self.addresses.get(address_id)

    def create_address(
        self,
        user_id: str,
        label: str,
        pincode: str,
        address_line: str | None = None,
        is_default: bool = False,
    ) -> dict[str, Any]:
        aid = f"cccc{self.next_addr_num:04d}-1111-1111-1111-111111111111"
        self.next_addr_num += 1
        row = {
            "id": aid,
            "user_id": user_id,
            "label": label,
            "pincode": pincode,
            "address_line": address_line,
            "is_default": is_default or len(self.list_addresses(user_id)) == 0,
        }
        self.addresses[aid] = row
        return row

    def delete_address(self, address_id: str, user_id: str) -> bool:
        addr = self.addresses.get(address_id)
        if addr and addr["user_id"] == user_id:
            del self.addresses[address_id]
            return True
        return False

    def get_latest_run(self, address_id: str) -> dict[str, Any] | None:
        matches = [r for r in self.runs.values() if r.get("address_id") == address_id]
        return matches[-1] if matches else None

    def create_run(self, address_id: str, summary: dict[str, Any]) -> dict[str, Any]:
        rid = self.next_run_id
        self.next_run_id += 1
        row = {
            "id": rid,
            "address_id": address_id,
            "status": "running",
            "summary": summary,
            "started_at": "2026-12-02T15:00:00Z",
        }
        self.runs[rid] = row
        return row

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        return self.runs.get(run_id)

    def update_run(self, run_id: int, **kwargs: Any) -> None:
        if run_id in self.runs:
            self.runs[run_id].update({k: v for k, v in kwargs.items() if v is not None})

    def list_castings(self) -> list[Any]:
        return []

    def get_results(self, address_id: str) -> dict[str, Any]:
        return {
            "address_id": address_id,
            "latest_run": self.get_latest_run(address_id),
            "events": [
                {
                    "id": 10,
                    "kind": "NEW",
                    "seen": False,
                    "products": {
                        "id": 1,
                        "address_id": address_id,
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

    def mark_events_seen(self, address_id: str, event_ids: list[int] | None = None) -> None:
        self.marked_calls.append((address_id, event_ids))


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
    assert client.get("/addresses").status_code == 401
    assert client.post("/refresh").status_code == 401


def test_bearer_auth_results_and_mark_seen_with_address() -> None:
    client, fake_db = _make_client()
    headers = {"Authorization": "Bearer secret-token"}
    addr_id = "aaaa1111-1111-1111-1111-111111111111"

    res = client.get(f"/results?address_id={addr_id}", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["address_id"] == addr_id
    assert body["events"][0]["products"]["image_url"] == "https://cdn.fcglcdn.com/101.webp"

    seen = client.post(
        "/events/mark-seen",
        headers=headers,
        json={"address_id": addr_id, "event_ids": [10]},
    )
    assert seen.status_code == 200
    assert fake_db.marked_calls == [(addr_id, [10])]


def test_user_login_address_crud_and_cross_user_isolation() -> None:
    client, _ = _make_client()
    login_bad = client.post("/auth/login", data={"username": "k8wi", "password": "wrong"})
    assert login_bad.status_code == 401

    login_ok = client.post(
        "/auth/login",
        data={"username": "k8wi", "password": "pw1"},
        follow_redirects=False,
    )
    assert login_ok.status_code == 303
    cookies = login_ok.cookies

    # Can list own addresses
    addrs = client.get("/addresses", cookies=cookies).json()["addresses"]
    assert len(addrs) == 1
    assert addrs[0]["pincode"] == "560043"

    # Pincode validation
    bad_addr = client.post("/addresses", cookies=cookies, json={"label": "Bad", "pincode": "123"})
    assert bad_addr.status_code == 422

    # Create a new address
    created = client.post(
        "/addresses",
        cookies=cookies,
        json={"label": "Office", "pincode": "560001"},
    )
    assert created.status_code == 201
    new_id = created.json()["address"]["id"]

    # Cannot access or delete another user's address
    other_addr = "bbbb2222-2222-2222-2222-222222222222"
    assert client.get(f"/results?address_id={other_addr}", cookies=cookies).status_code == 403
    assert client.post("/refresh", cookies=cookies, json={"address_id": other_addr}).status_code == 403
    assert client.delete(f"/addresses/{other_addr}", cookies=cookies).status_code == 404

    # Can delete own new address
    assert client.delete(f"/addresses/{new_id}", cookies=cookies).status_code == 200


def test_stale_running_run_auto_recovers_and_timeout_does_not_deadlock(monkeypatch) -> None:
    import time
    from app.jobs import RefreshManager

    client, fake_db = _make_client()
    addr_id = "aaaa1111-1111-1111-1111-111111111111"
    # Simulate a run orphaned by a previous server crash/OOM 5 minutes ago.
    fake_db.runs[99] = {
        "id": 99,
        "address_id": addr_id,
        "status": "running",
        "started_at": "2020-01-01T00:00:00Z",
        "summary": {"sites": {"bigbasket": {"status": "running", "message": "Scraping bigbasket..."}}},
    }

    headers = {"Authorization": "Bearer secret-token"}
    res = client.get(f"/results?address_id={addr_id}", headers=headers)
    assert res.status_code == 200
    latest = res.json()["latest_run"]
    assert latest["status"] == "failed"
    assert latest["summary"]["sites"]["bigbasket"]["status"] == "failed"

    # Also verify _run_scraper_with_timeout does not block in ThreadPoolExecutor shutdown
    class HangingScraper:
        max_attempts = 1
        def search_with_retries(self, query, on_progress=None):
            time.sleep(5.0)
            return []

    monkeypatch.setattr("app.jobs.build_scraper", lambda site, cfg: HangingScraper())
    cfg = client.app.state.config
    fast_cfg = Config(**{**cfg.__dict__, "site_timeout_seconds": 0.2})  # type: ignore[arg-type]
    mgr = RefreshManager(fast_cfg, fake_db)  # type: ignore[arg-type]
    t0 = time.monotonic()
    try:
        mgr._run_scraper_with_timeout(1, "bigbasket", fast_cfg)
        assert False, "Expected TimeoutError"
    except TimeoutError:
        pass
    assert (time.monotonic() - t0) < 1.5
