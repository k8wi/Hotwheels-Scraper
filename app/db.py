"""Supabase PostgREST database client (server-side only, zero local state)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import requests

from app.models import Casting


class DatabaseError(RuntimeError):
    """Raised when Supabase is unreachable, paused, over quota, or missing schema."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SupabaseDB:
    """Thin HTTPS client for Supabase PostgREST using the server-side service_role key."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.base_url = f"{supabase_url.rstrip('/')}/rest/v1"
        self.timeout_seconds = timeout_seconds
        self.session = requests.Session()
        self.session.headers.update(
            {
                "apikey": service_role_key,
                "Authorization": f"Bearer {service_role_key}",
                "Content-Type": "application/json",
            }
        )

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {"Prefer": prefer} if prefer else {}
        try:
            resp = self.session.request(
                method=method,
                url=url,
                params=params,
                json=json_body,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except requests.RequestException as exc:
            raise DatabaseError(
                f"Supabase unreachable (project may be paused or offline): {exc}"
            ) from exc

        if resp.status_code == 402:
            raise DatabaseError("Supabase quota exceeded (HTTP 402). Check plan usage.")

        if not resp.ok:
            text = resp.text[:400]
            if resp.status_code == 404 or "PGRST205" in text or "Could not find the table" in text:
                raise DatabaseError(
                    "Supabase tables not found. Run scripts/schema.sql in Supabase SQL Editor."
                )
            raise DatabaseError(f"Supabase error ({resp.status_code}): {text}")

        if not resp.text.strip():
            return None
        return resp.json()

    def ping(self) -> bool:
        """Verify Supabase connectivity and that core tables exist."""
        self._request("GET", "runs", params={"select": "id", "limit": "1"})
        return True

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        """Look up a user row by username from the users table."""
        rows = self._request(
            "GET",
            "users",
            params={
                "select": "id,username,password",
                "username": f"eq.{username}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def list_castings(self) -> list[Casting]:
        """Fetch all castings from the DB for title classification."""
        rows = self._request(
            "GET",
            "castings",
            params={
                "select": "id,name,year,series,is_treasure_hunt,is_super_th,car_type",
                "limit": "5000",
            },
        )
        return [
            Casting(
                id=row["id"],
                name=row["name"],
                year=row.get("year"),
                series=row.get("series"),
                is_treasure_hunt=bool(row.get("is_treasure_hunt", False)),
                is_super_th=bool(row.get("is_super_th", False)),
                car_type=str(row.get("car_type") or "real"),
            )
            for row in (rows or [])
        ]

    def upsert_castings(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Upsert casting definitions into the castings table."""
        if not rows:
            return []
        return (
            self._request(
                "POST",
                "castings",
                params={"on_conflict": "name,year,series"},
                json_body=rows,
                prefer="resolution=merge-duplicates,return=representation",
            )
            or []
        )

    def get_products_by_site(self, site: str) -> dict[str, dict[str, Any]]:
        """Fetch existing products for one site, keyed by external product_id."""
        rows = self._request(
            "GET",
            "products",
            params={
                "select": "id,site,product_id,name,url,price,image_url,in_stock,casting_id,tier,last_in_stock_at",
                "site": f"eq.{site}",
                "limit": "5000",
            },
        )
        return {row["product_id"]: row for row in (rows or [])}

    def upsert_products(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Bulk upsert products by (site, product_id) and return DB rows with IDs."""
        if not rows:
            return []
        return (
            self._request(
                "POST",
                "products",
                params={"on_conflict": "site,product_id"},
                json_body=rows,
                prefer="resolution=merge-duplicates,return=representation",
            )
            or []
        )

    def insert_events(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Insert stock change event rows."""
        if not rows:
            return []
        return (
            self._request(
                "POST",
                "events",
                json_body=rows,
                prefer="return=representation",
            )
            or []
        )

    def create_run(self, summary: dict[str, Any]) -> dict[str, Any]:
        """Insert a new 'running' row into runs and return it."""
        rows = self._request(
            "POST",
            "runs",
            json_body={"status": "running", "summary": summary},
            prefer="return=representation",
        )
        return rows[0]

    def update_run(
        self,
        run_id: int,
        status: str | None = None,
        summary: dict[str, Any] | None = None,
        finished: bool = False,
    ) -> None:
        """Update run status, progress summary, and optional finished_at timestamp."""
        payload: dict[str, Any] = {}
        if status is not None:
            payload["status"] = status
        if summary is not None:
            payload["summary"] = summary
        if finished:
            payload["finished_at"] = _utc_now_iso()
        if not payload:
            return
        self._request("PATCH", "runs", params={"id": f"eq.{run_id}"}, json_body=payload)

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "runs",
            params={"select": "id,started_at,finished_at,status,summary", "id": f"eq.{run_id}"},
        )
        return rows[0] if rows else None

    def get_active_run(self) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "runs",
            params={
                "select": "id,started_at,finished_at,status,summary",
                "status": "eq.running",
                "order": "started_at.desc",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_latest_run(self) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "runs",
            params={
                "select": "id,started_at,finished_at,status,summary",
                "order": "started_at.desc",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_site_statuses(self) -> list[dict[str, Any]]:
        return (
            self._request(
                "GET",
                "site_status",
                params={"select": "site,last_success_at,last_error,consecutive_failures"},
            )
            or []
        )

    def record_site_success(self, site: str) -> None:
        self._request(
            "POST",
            "site_status",
            params={"on_conflict": "site"},
            json_body={
                "site": site,
                "last_success_at": _utc_now_iso(),
                "last_error": None,
                "consecutive_failures": 0,
            },
            prefer="resolution=merge-duplicates",
        )

    def record_site_failure(self, site: str, error: str) -> int:
        existing = (
            self._request(
                "GET",
                "site_status",
                params={"select": "consecutive_failures", "site": f"eq.{site}"},
            )
            or []
        )
        prev_failures = int(existing[0]["consecutive_failures"]) if existing else 0
        new_failures = prev_failures + 1
        self._request(
            "POST",
            "site_status",
            params={"on_conflict": "site"},
            json_body={
                "site": site,
                "last_error": error[:500],
                "consecutive_failures": new_failures,
            },
            prefer="resolution=merge-duplicates",
        )
        return new_failures

    def get_results(self) -> dict[str, Any]:
        """Return recent events, currently in-stock products, site health, and latest run."""
        events = (
            self._request(
                "GET",
                "events",
                params={
                    "select": "id,kind,old_price,new_price,created_at,seen,products!inner(id,site,product_id,name,url,price,image_url,in_stock,tier)",
                    "order": "seen.asc,created_at.desc",
                    "limit": "100",
                },
            )
            or []
        )
        products = (
            self._request(
                "GET",
                "products",
                params={
                    "select": "id,site,product_id,name,url,price,image_url,in_stock,tier,first_seen_at,last_seen_at,last_in_stock_at",
                    "order": "tier.asc,in_stock.desc,last_in_stock_at.desc.nullslast,name.asc",
                    "limit": "500",
                },
            )
            or []
        )
        latest_run = self.get_latest_run()
        site_statuses = self.get_site_statuses()

        # Sort events: unseen first, then tier asc (1->2->3), then newest created_at desc.
        events_sorted = sorted(
            events,
            key=lambda e: (
                bool(e.get("seen", False)),
                int((e.get("products") or {}).get("tier", 2)),
            ),
        )

        return {
            "latest_run": latest_run,
            "events": events_sorted,
            "products": products,
            "site_statuses": site_statuses,
        }

    def mark_events_seen(self, event_ids: list[int] | None = None) -> None:
        if event_ids:
            id_list = ",".join(str(int(i)) for i in event_ids)
            self._request(
                "PATCH",
                "events",
                params={"id": f"in.({id_list})"},
                json_body={"seen": True},
            )
        else:
            self._request(
                "PATCH",
                "events",
                params={"seen": "eq.false"},
                json_body={"seen": True},
            )
