"""Background refresh job manager scoped per delivery address."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from app.classify import CastingClassifier, load_castings_from_csv
from app.config import Config
from app.db import SupabaseDB
from app.diff import deduplicate_products, diff_products
from app.filters import filter_car_products
from app.models import Product
from app.notifier import Notifier
from app.scrapers import build_scraper

logger = logging.getLogger(__name__)


class RateLimitError(RuntimeError):
    """Raised when /refresh is called before the cooldown window elapses."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"Please wait {retry_after}s before refreshing again.")
        self.retry_after = retry_after


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


class RefreshManager:
    """Coordinates on-demand background scrape runs per address without blocking FastAPI."""

    def __init__(self, config: Config, db: SupabaseDB) -> None:
        self.config = config
        self.db = db
        self.notifier = Notifier(config.telegram_bot_token, config.telegram_chat_id)
        self._lock = threading.Lock()
        self._active_by_address: dict[str, int] = {}
        self._live_summaries: dict[int, dict[str, Any]] = {}
        self._run_address_map: dict[int, str] = {}
        self._last_started_by_address: dict[str, float] = {}

    def start_refresh(self, address: dict[str, Any]) -> tuple[int, bool]:
        """Start a background refresh run for `address`, or return its active run_id."""
        address_id = str(address["id"])
        pincode = str(address.get("pincode") or self.config.pincode)
        address_line = str(address.get("address_line") or "").strip()
        location_query = f"{address_line}, {pincode}".strip(", ") if address_line else pincode

        with self._lock:
            existing_run_id = self._active_by_address.get(address_id)
            if existing_run_id is not None:
                return existing_run_id, True

            last_started = self._last_started_by_address.get(address_id)
            if last_started is not None and self.config.refresh_cooldown_seconds > 0:
                elapsed = time.monotonic() - last_started
                remaining = int(self.config.refresh_cooldown_seconds - elapsed)
                if remaining > 0:
                    raise RateLimitError(remaining)

            latest = self.db.get_latest_run(address_id)
            if latest and latest.get("status") != "running" and self.config.refresh_cooldown_seconds > 0:
                started_dt = _parse_iso(latest.get("started_at"))
                if started_dt is not None:
                    elapsed = (datetime.now(timezone.utc) - started_dt).total_seconds()
                    remaining = int(self.config.refresh_cooldown_seconds - elapsed)
                    if remaining > 0:
                        raise RateLimitError(remaining)

            initial_summary: dict[str, Any] = {
                "pincode": pincode,
                "sites": {
                    site: {"status": "pending", "message": "Waiting...", "count": 0, "events": 0}
                    for site in self.config.enabled_sites
                },
            }
            run_row = self.db.create_run(address_id, initial_summary)
            run_id = int(run_row["id"])
            self._active_by_address[address_id] = run_id
            self._run_address_map[run_id] = address_id
            self._live_summaries[run_id] = initial_summary
            self._last_started_by_address[address_id] = time.monotonic()

        run_config = replace(self.config, pincode=pincode, location_query=location_query)
        worker = threading.Thread(
            target=self._execute_run,
            args=(run_id, address_id, run_config),
            name=f"refresh-run-{run_id}",
            daemon=True,
        )
        worker.start()
        return run_id, False

    def is_run_active(self, run_id: int) -> bool:
        with self._lock:
            addr_id = self._run_address_map.get(run_id)
            return addr_id is not None and self._active_by_address.get(addr_id) == run_id

    def reconcile_stale_run(self, row: dict[str, Any] | None, stale_after_seconds: int = 20) -> dict[str, Any] | None:
        """Mark an orphaned DB 'running' row as failed if no worker owns it anymore."""
        if not row or row.get("status") != "running":
            return row
        run_id = int(row["id"])
        if self.is_run_active(run_id):
            return row

        started_dt = _parse_iso(row.get("started_at"))
        if started_dt is not None:
            age = (datetime.now(timezone.utc) - started_dt).total_seconds()
            if age < stale_after_seconds:
                return row

        summary = dict(row.get("summary") or {})
        sites = dict(summary.get("sites") or {})
        for site_name, info in list(sites.items()):
            if isinstance(info, dict) and info.get("status") in ("running", "pending"):
                info = dict(info)
                info["status"] = "failed"
                info["message"] = "Interrupted (worker timed out or restarted)"
                sites[site_name] = info
        summary["sites"] = sites

        try:
            self.db.update_run(run_id=run_id, status="failed", summary=summary, finished=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to mark stale run %s as failed: %s", run_id, exc)

        updated = dict(row)
        updated["status"] = "failed"
        updated["summary"] = summary
        updated["finished_at"] = _utc_now_iso()
        return updated

    def get_status(self, run_id: int) -> dict[str, Any] | None:
        """Return live in-memory status for an active run, or persisted DB run."""
        with self._lock:
            live = self._live_summaries.get(run_id)
            addr_id = self._run_address_map.get(run_id)
            is_active = addr_id is not None and self._active_by_address.get(addr_id) == run_id

        if is_active and live is not None:
            return {
                "id": run_id,
                "address_id": addr_id,
                "status": "running",
                "summary": live,
            }

        row = self.db.get_run(run_id)
        if row is None and live is not None:
            return {"id": run_id, "address_id": addr_id, "status": "done", "summary": live}
        return self.reconcile_stale_run(row)

    def _update_site_progress(
        self,
        run_id: int,
        site: str,
        status: str,
        message: str,
        count: int | None = None,
        events: int | None = None,
        error: str | None = None,
        flush_db: bool = False,
    ) -> None:
        with self._lock:
            summary = self._live_summaries.get(run_id)
            if summary is None:
                return
            site_entry = summary["sites"].setdefault(site, {})
            site_entry["status"] = status
            site_entry["message"] = message
            if count is not None:
                site_entry["count"] = count
            if events is not None:
                site_entry["events"] = events
            if error is not None:
                site_entry["error"] = error
            snapshot = {
                "pincode": summary.get("pincode", ""),
                "sites": {k: dict(v) for k, v in summary["sites"].items()},
            }

        if flush_db:
            try:
                self.db.update_run(run_id, summary=snapshot)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to flush progress for run %s: %s", run_id, exc)

    def _load_classifier(self) -> CastingClassifier:
        castings = self.db.list_castings()
        if not castings:
            castings = load_castings_from_csv(self.config.castings_csv_path)
        return CastingClassifier(castings)

    def _run_scraper_with_timeout(
        self,
        run_id: int,
        site: str,
        run_config: Config,
    ) -> list[Product]:
        scraper = build_scraper(site, run_config)

        def _on_progress(items: list[Product], msg: str) -> None:
            self._update_site_progress(
                run_id=run_id,
                site=site,
                status="running",
                message=msg,
                count=len(items),
                flush_db=False,
            )

        # Do NOT use `with ThreadPoolExecutor` here: __exit__ calls shutdown(wait=True),
        # which deadlocks forever if a timed-out Playwright call is stuck in the worker thread.
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = pool.submit(scraper.search_with_retries, run_config.search_query, _on_progress)
        try:
            return future.result(timeout=run_config.site_timeout_seconds)
        except concurrent.futures.TimeoutError as exc:
            raise TimeoutError(
                f"{site} timed out after {run_config.site_timeout_seconds}s"
            ) from exc
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _execute_run(self, run_id: int, address_id: str, run_config: Config) -> None:
        overall_ok = False
        try:
            classifier = self._load_classifier()
            any_success = False

            for site in run_config.enabled_sites:
                self._update_site_progress(
                    run_id=run_id,
                    site=site,
                    status="running",
                    message=f"Scraping {site} ({run_config.pincode})...",
                    flush_db=True,
                )
                try:
                    raw_products = self._run_scraper_with_timeout(run_id, site, run_config)
                    products = (
                        filter_car_products(raw_products)
                        if run_config.car_only_filter
                        else raw_products
                    )
                    products = deduplicate_products(products)

                    existing_by_id = self.db.get_products_by_site(address_id, site)
                    is_first_run = len(existing_by_id) == 0

                    if not products and not is_first_run:
                        raise RuntimeError(
                            f"{site} returned 0 matching car products while DB had {len(existing_by_id)}"
                        )

                    now_iso = _utc_now_iso()
                    upsert_rows: list[dict[str, Any]] = []
                    for prod in products:
                        cls_res = classifier.classify(prod.name)
                        prev = existing_by_id.get(prod.product_id)
                        last_in_stock = (
                            now_iso
                            if prod.in_stock
                            else (prev.get("last_in_stock_at") if prev else None)
                        )
                        upsert_rows.append(
                            {
                                "address_id": address_id,
                                "site": prod.site,
                                "product_id": prod.product_id,
                                "name": prod.name,
                                "url": prod.url,
                                "price": prod.price,
                                "image_url": prod.image_url,
                                "in_stock": prod.in_stock,
                                "casting_id": cls_res.casting_id,
                                "tier": cls_res.tier,
                                "last_seen_at": now_iso,
                                "last_in_stock_at": last_in_stock,
                            }
                        )

                    upserted = self.db.upsert_products(upsert_rows)
                    db_id_map = {row["product_id"]: int(row["id"]) for row in upserted}

                    event_count = 0
                    if is_first_run:
                        msg = f"Baseline saved: {len(products)} items"
                    else:
                        events = diff_products(
                            previous_by_id=existing_by_id,
                            current=products,
                            alert_on_price_drop=run_config.alert_on_price_drop,
                            track_out_of_stock=False,
                        )
                        event_rows = []
                        for ev in events:
                            db_pid = db_id_map.get(ev.product.product_id)
                            if db_pid is None:
                                continue
                            event_rows.append(
                                {
                                    "product_id": db_pid,
                                    "kind": ev.kind.value,
                                    "old_price": ev.old_price,
                                    "new_price": ev.new_price,
                                    "seen": False,
                                }
                            )
                        if event_rows:
                            self.db.insert_events(event_rows)
                            self.notifier.notify_events(events)
                        event_count = len(event_rows)
                        msg = f"Done: {len(products)} cars, {event_count} new event(s)"

                    self.db.record_site_success(address_id, site)
                    self._update_site_progress(
                        run_id=run_id,
                        site=site,
                        status="done",
                        message=msg,
                        count=len(products),
                        events=event_count,
                        flush_db=True,
                    )
                    any_success = True

                except Exception as exc:  # noqa: BLE001
                    logger.exception("[%s] Refresh failed: %s", site, exc)
                    try:
                        self.db.record_site_failure(address_id, site, str(exc))
                    except Exception:  # noqa: BLE001
                        pass
                    self._update_site_progress(
                        run_id=run_id,
                        site=site,
                        status="failed",
                        message=f"Failed: {exc}",
                        error=str(exc),
                        flush_db=True,
                    )

            overall_ok = any_success or not run_config.enabled_sites

        except Exception as exc:  # noqa: BLE001
            logger.exception("Refresh run %s crashed: %s", run_id, exc)
            overall_ok = False
        finally:
            with self._lock:
                final_summary = self._live_summaries.get(run_id, {"sites": {}})
                if self._active_by_address.get(address_id) == run_id:
                    self._active_by_address.pop(address_id, None)
            try:
                self.db.update_run(
                    run_id=run_id,
                    status="done" if overall_ok else "failed",
                    summary=final_summary,
                    finished=True,
                )
                self.db.prune_old_records(address_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to finalize/prune run %s: %s", run_id, exc)
