"""FunCorp India scraper using Shopify collection/suggest JSON endpoints."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote_plus

import requests

from app.models import Product
from app.scrapers.base import DEFAULT_USER_AGENT, BaseScraper, ProgressCallback, human_delay

logger = logging.getLogger(__name__)

FUNCORP_ORIGIN = "https://www.funcorp.in"
COLLECTION_JSON_URL = "https://www.funcorp.in/collections/hot-wheels/products.json"
SUGGEST_JSON_URL = "https://www.funcorp.in/search/suggest.json"


def _parse_price(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    cleaned = re.sub(r"[^\d.]", "", str(value))
    if not cleaned:
        return None
    try:
        parsed = float(cleaned)
        return parsed if parsed > 0 else None
    except ValueError:
        return None


def parse_funcorp_collection_products(items: list[dict[str, Any]]) -> list[Product]:
    """Convert Shopify /products.json product dicts into normalized Product objects."""
    products: list[Product] = []
    for item in items:
        pid = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        handle = str(item.get("handle") or "").strip()
        if not pid or not title or not handle:
            continue

        variants = item.get("variants") or []
        available_prices = [
            _parse_price(v.get("price"))
            for v in variants
            if isinstance(v, dict) and v.get("available")
        ]
        available_prices = [p for p in available_prices if p is not None]
        all_prices = [
            _parse_price(v.get("price"))
            for v in variants
            if isinstance(v, dict)
        ]
        all_prices = [p for p in all_prices if p is not None]

        in_stock = any(isinstance(v, dict) and bool(v.get("available")) for v in variants)
        price = min(available_prices) if available_prices else (min(all_prices) if all_prices else None)

        images = item.get("images") or []
        image_url = None
        if images and isinstance(images[0], dict):
            image_url = images[0].get("src")

        products.append(
            Product(
                site="funcorp",
                product_id=pid,
                name=title,
                url=f"{FUNCORP_ORIGIN}/products/{handle}",
                price=price,
                in_stock=in_stock,
                image_url=image_url,
            )
        )
    return products


def parse_funcorp_suggest_products(items: list[dict[str, Any]]) -> list[Product]:
    """Convert Shopify /search/suggest.json product dicts into normalized Product objects."""
    products: list[Product] = []
    for item in items:
        pid = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        raw_url = str(item.get("url") or "").strip()
        if not pid or not title or not raw_url:
            continue
        url = raw_url if raw_url.startswith("http") else f"{FUNCORP_ORIGIN}{raw_url}"
        url = url.split("?")[0]
        price = _parse_price(item.get("price"))
        image_url = item.get("image") or (
            (item.get("featured_image") or {}).get("url")
            if isinstance(item.get("featured_image"), dict)
            else None
        )
        products.append(
            Product(
                site="funcorp",
                product_id=pid,
                name=title,
                url=url,
                price=price,
                in_stock=bool(item.get("available", False)),
                image_url=image_url,
            )
        )
    return products


class FunCorpScraper(BaseScraper):
    """Scraper for FunCorp India (Shopify JSON)."""

    site_name = "funcorp"
    requires_auth = False

    def search(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "en-IN,en;q=0.9",
        }
        sess = requests.Session()
        merged: dict[str, Product] = {}

        if on_progress is not None:
            on_progress([], "Fetching FunCorp catalog...")

        if "hot wheel" in query.lower():
            for page_no in range(1, self.config.max_pages + 1):
                resp = sess.get(
                    COLLECTION_JSON_URL,
                    params={"limit": 250, "page": page_no},
                    headers=headers,
                    timeout=20,
                )
                resp.raise_for_status()
                raw_items = resp.json().get("products") or []
                if not raw_items:
                    break
                for prod in parse_funcorp_collection_products(raw_items):
                    merged[prod.product_id] = prod
                if on_progress is not None:
                    on_progress(list(merged.values()), f"Fetched page {page_no} ({len(merged)} items)")
                if len(raw_items) < 250:
                    break
                human_delay(0.6, 1.2)
        else:
            resp = sess.get(
                SUGGEST_JSON_URL,
                params={"q": query, "resources[type]": "product", "resources[limit]": 10},
                headers=headers,
                timeout=20,
            )
            resp.raise_for_status()
            raw_items = (
                resp.json().get("resources", {}).get("results", {}).get("products") or []
            )
            for prod in parse_funcorp_suggest_products(raw_items):
                merged[prod.product_id] = prod
            if on_progress is not None:
                on_progress(list(merged.values()), f"Loaded suggest results ({len(merged)} items)")

        results = list(merged.values())
        if not results:
            raise RuntimeError("FunCorp returned 0 products")
        logger.info("[funcorp] Extracted %d unique products", len(results))
        return results
