"""Supabase PostgREST database client (server-side only, zero local state)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from app.models import Casting


class DatabaseError(RuntimeError):
    """Raised when Supabase is unreachable, paused, over quota, or missing schema."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _days_ago_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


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

    def list_addresses(self, user_id: str) -> list[dict[str, Any]]:
        """List saved addresses for a user, default first then oldest."""
        return (
            self._request(
                "GET",
                "addresses",
                params={
                    "select": "id,user_id,label,pincode,address_line,is_default,created_at",
                    "user_id": f"eq.{user_id}",
                    "order": "is_default.desc,created_at.asc",
                },
            )
            or []
        )

    def get_address(self, address_id: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "addresses",
            params={
                "select": "id,user_id,label,pincode,address_line,is_default,created_at",
                "id": f"eq.{address_id}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def create_address(
        self,
        user_id: str,
        label: str,
        pincode: str,
        address_line: str | None = None,
        is_default: bool = False,
    ) -> dict[str, Any]:
        """Insert a new address linked to user_id."""
        existing = self.list_addresses(user_id)
        make_default = is_default or len(existing) == 0
        if make_default and existing:
            self._request(
                "PATCH",
                "addresses",
                params={"user_id": f"eq.{user_id}"},
                json_body={"is_default": False},
            )
        rows = self._request(
            "POST",
            "addresses",
            json_body={
                "user_id": user_id,
                "label": label,
                "pincode": pincode,
                "address_line": address_line or None,
                "is_default": make_default,
            },
            prefer="return=representation",
        )
        return rows[0]

    def delete_address(self, address_id: str, user_id: str) -> bool:
        """Delete an address owned by user_id (cascades products, events, runs)."""
        rows = self._request(
            "DELETE",
            "addresses",
            params={"id": f"eq.{address_id}", "user_id": f"eq.{user_id}"},
            prefer="return=representation",
        )
        return bool(rows)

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

    def get_products_by_site(self, address_id: str, site: str) -> dict[str, dict[str, Any]]:
        """Fetch existing products for one address and site, keyed by external product_id."""
        rows = self._request(
            "GET",
            "products",
            params={
                "select": "id,address_id,site,product_id,name,url,price,image_url,in_stock,casting_id,tier,last_in_stock_at",
                "address_id": f"eq.{address_id}",
                "site": f"eq.{site}",
                "limit": "5000",
            },
        )
        return {row["product_id"]: row for row in (rows or [])}

    def upsert_products(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Bulk upsert products by (address_id, site, product_id) and return DB rows with IDs."""
        if not rows:
            return []
        return (
            self._request(
                "POST",
                "products",
                params={"on_conflict": "address_id,site,product_id"},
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

    def create_run(self, address_id: str, summary: dict[str, Any]) -> dict[str, Any]:
        """Insert a new 'running' row into runs for an address and return it."""
        rows = self._request(
            "POST",
            "runs",
            json_body={"address_id": address_id, "status": "running", "summary": summary},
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
            params={
                "select": "id,address_id,started_at,finished_at,status,summary",
                "id": f"eq.{run_id}",
            },
        )
        return rows[0] if rows else None

    def get_latest_run(self, address_id: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "runs",
            params={
                "select": "id,address_id,started_at,finished_at,status,summary",
                "address_id": f"eq.{address_id}",
                "order": "started_at.desc",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_site_statuses(self, address_id: str) -> list[dict[str, Any]]:
        return (
            self._request(
                "GET",
                "site_status",
                params={
                    "select": "address_id,site,last_success_at,last_error,consecutive_failures",
                    "address_id": f"eq.{address_id}",
                },
            )
            or []
        )

    def record_site_success(self, address_id: str, site: str) -> None:
        self._request(
            "POST",
            "site_status",
            params={"on_conflict": "address_id,site"},
            json_body={
                "address_id": address_id,
                "site": site,
                "last_success_at": _utc_now_iso(),
                "last_error": None,
                "consecutive_failures": 0,
            },
            prefer="resolution=merge-duplicates",
        )

    def record_site_failure(self, address_id: str, site: str, error: str) -> int:
        existing = (
            self._request(
                "GET",
                "site_status",
                params={
                    "select": "consecutive_failures",
                    "address_id": f"eq.{address_id}",
                    "site": f"eq.{site}",
                },
            )
            or []
        )
        prev_failures = int(existing[0]["consecutive_failures"]) if existing else 0
        new_failures = prev_failures + 1
        self._request(
            "POST",
            "site_status",
            params={"on_conflict": "address_id,site"},
            json_body={
                "address_id": address_id,
                "site": site,
                "last_error": error[:500],
                "consecutive_failures": new_failures,
            },
            prefer="resolution=merge-duplicates",
        )
        return new_failures

    def get_results(self, address_id: str) -> dict[str, Any]:
        """Return recent events, products, site health, and latest run for one address."""
        events = (
            self._request(
                "GET",
                "events",
                params={
                    "select": "id,kind,old_price,new_price,created_at,seen,products!inner(id,address_id,site,product_id,name,url,price,image_url,in_stock,tier)",
                    "products.address_id": f"eq.{address_id}",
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
                    "select": "id,address_id,site,product_id,name,url,price,image_url,in_stock,tier,first_seen_at,last_seen_at,last_in_stock_at",
                    "address_id": f"eq.{address_id}",
                    "order": "tier.asc,in_stock.desc,last_in_stock_at.desc.nullslast,name.asc",
                    "limit": "500",
                },
            )
            or []
        )
        latest_run = self.get_latest_run(address_id)
        site_statuses = self.get_site_statuses(address_id)

        events_sorted = sorted(
            events,
            key=lambda e: (
                bool(e.get("seen", False)),
                int((e.get("products") or {}).get("tier", 2)),
            ),
        )

        return {
            "address_id": address_id,
            "latest_run": latest_run,
            "events": events_sorted,
            "products": products,
            "site_statuses": site_statuses,
        }

    def mark_events_seen(self, address_id: str, event_ids: list[int] | None = None) -> None:
        """Mark unseen events as seen strictly within the given address_id."""
        if event_ids:
            # Verify IDs belong to this address_id before patching.
            id_csv = ",".join(str(int(i)) for i in event_ids)
            matching = (
                self._request(
                    "GET",
                    "events",
                    params={
                        "select": "id,products!inner(address_id)",
                        "id": f"in.({id_csv})",
                        "products.address_id": f"eq.{address_id}",
                    },
                )
                or []
            )
            target_ids = [int(row["id"]) for row in matching]
        else:
            unseen = (
                self._request(
                    "GET",
                    "events",
                    params={
                        "select": "id,products!inner(address_id)",
                        "seen": "eq.false",
                        "products.address_id": f"eq.{address_id}",
                    },
                )
                or []
            )
            target_ids = [int(row["id"]) for row in unseen]

        if not target_ids:
            return
        target_csv = ",".join(str(i) for i in target_ids)
        self._request(
            "PATCH",
            "events",
            params={"id": f"in.({target_csv})"},
            json_body={"seen": True},
        )

    def prune_old_records(
        self,
        address_id: str,
        runs_days: int = 14,
        events_days: int = 30,
        stale_products_days: int = 60,
    ) -> None:
        """Keep DB size bounded by removing old runs, old seen events, and stale OOS products."""
        self._request(
            "DELETE",
            "runs",
            params={
                "address_id": f"eq.{address_id}",
                "status": "neq.running",
                "started_at": f"lt.{_days_ago_iso(runs_days)}",
            },
        )
        old_events = (
            self._request(
                "GET",
                "events",
                params={
                    "select": "id,products!inner(address_id)",
                    "seen": "eq.true",
                    "created_at": f"lt.{_days_ago_iso(events_days)}",
                    "products.address_id": f"eq.{address_id}",
                    "limit": "500",
                },
            )
            or []
        )
        if old_events:
            id_csv = ",".join(str(int(row["id"])) for row in old_events)
            self._request("DELETE", "events", params={"id": f"in.({id_csv})"})

        self._request(
            "DELETE",
            "products",
            params={
                "address_id": f"eq.{address_id}",
                "in_stock": "eq.false",
                "last_seen_at": f"lt.{_days_ago_iso(stale_products_days)}",
            },
        )
