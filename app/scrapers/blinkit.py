"""Blinkit scraper using Playwright + v1/layout/search JSON interception."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus

from app.models import Product
from app.scrapers.base import BaseScraper, ProgressCallback, human_delay, is_playwright_available

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Response

logger = logging.getLogger(__name__)

# All Blinkit URLs, API markers, and CSS selectors live here for easy maintenance.
BLINKIT_ORIGIN = "https://blinkit.com"
SEARCH_URL_TEMPLATE = "https://blinkit.com/s/?q={query}"
API_SEARCH_MARKER = "/v1/layout/search"

SELECTORS = {
    "location_input": 'input[placeholder*="search delivery location" i]',
    "location_option": 'div[class*="LocationSearchList__LocationListContainer"]',
    "location_header_btn": 'div[class*="LocationBar__Container"], button:has-text("Select Location")',
}


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "hot-wheels"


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


def _extract_text(field: Any) -> str:
    if isinstance(field, dict):
        return str(field.get("text") or "").strip()
    if isinstance(field, str):
        return field.strip()
    return ""


def _extract_image_url(data: dict[str, Any]) -> str | None:
    img = data.get("image")
    if isinstance(img, dict) and img.get("url"):
        return str(img["url"]).strip()

    media = data.get("media_container")
    if isinstance(media, dict):
        for item in media.get("items") or []:
            if isinstance(item, dict):
                m_img = item.get("image")
                if isinstance(m_img, dict) and m_img.get("url"):
                    return str(m_img["url"]).strip()
    return None


def parse_blinkit_snippet(snippet: dict[str, Any]) -> Product | None:
    """Convert one snippet from Blinkit's v1/layout/search into a Product."""
    data = snippet.get("data")
    if not isinstance(data, dict):
        return None

    pid = str(
        data.get("product_id") or (data.get("identity") or {}).get("id") or ""
    ).strip()
    name = _extract_text(data.get("display_name")) or _extract_text(data.get("name"))
    if not pid or not pid.isdigit() or not name:
        return None

    brand = _extract_text(data.get("brand_name"))
    if brand and brand.lower() not in name.lower():
        full_name = f"{brand} {name}"
    else:
        full_name = name

    price = _parse_price(_extract_text(data.get("normal_price"))) or _parse_price(
        _extract_text(data.get("mrp"))
    )

    is_sold_out = bool(data.get("is_sold_out", False))
    raw_inventory = data.get("inventory")
    try:
        has_inventory = int(raw_inventory) > 0 if raw_inventory is not None else True
    except (TypeError, ValueError):
        has_inventory = True
    in_stock = (not is_sold_out) and has_inventory

    image_url = _extract_image_url(data)
    url = f"{BLINKIT_ORIGIN}/prn/{_slugify(full_name)}/prid/{pid}"

    return Product(
        site="blinkit",
        product_id=pid,
        name=full_name,
        url=url,
        price=price,
        in_stock=in_stock,
        image_url=image_url,
    )


def parse_blinkit_search_payload(payload: dict[str, Any]) -> list[Product]:
    """Parse Blinkit's v1/layout/search JSON response into Products."""
    products: list[Product] = []
    snippets = (payload.get("response") or {}).get("snippets") or []
    for snippet in snippets:
        if not isinstance(snippet, dict):
            continue
        parsed = parse_blinkit_snippet(snippet)
        if parsed is not None:
            products.append(parsed)
        # Some container snippets hold nested `items` lists.
        nested_items = (snippet.get("data") or {}).get("items") or []
        for sub in nested_items:
            if isinstance(sub, dict):
                sub_prod = parse_blinkit_snippet(sub)
                if sub_prod is not None:
                    products.append(sub_prod)
    return products


class BlinkitScraper(BaseScraper):
    """Scraper for Blinkit India search pages."""

    site_name = "blinkit"
    requires_auth = False
    max_attempts = 2

    def search(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        if not is_playwright_available():
            raise RuntimeError(
                "Blinkit requires Playwright/Chromium (run on Render Docker or install playwright locally)."
            )
        return self.run_in_browser(
            lambda page, ctx: self._scrape_search(page, ctx, query, on_progress=on_progress)
        )

    def _apply_location(self, page: Page, location_query: str, on_select: Any) -> bool:
        if not location_query:
            return False
        try:
            loc_inp = page.locator(SELECTORS["location_input"]).first
            if not loc_inp.is_visible(timeout=4_000):
                hdr = page.locator(SELECTORS["location_header_btn"]).first
                if hdr.is_visible(timeout=2_500):
                    hdr.click(timeout=3_000)
                    page.wait_for_timeout(1_000)

            if not loc_inp.is_visible(timeout=3_000):
                return False

            loc_inp.click(timeout=3_000)
            loc_inp.fill(location_query)
            page.wait_for_timeout(2_500)

            options = page.locator(SELECTORS["location_option"])
            if options.count() == 0:
                return False

            # Pick the first matching option (avoid "Detect my location").
            for idx in range(options.count()):
                opt = options.nth(idx)
                text = (opt.inner_text() or "").strip()
                if not text or "detect my location" in text.lower():
                    continue
                if on_select is not None:
                    on_select()
                opt.click(timeout=3_000)
                page.wait_for_timeout(4_500)
                logger.info("[blinkit] Selected location: %s", text.replace("\n", " "))
                return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("[blinkit] Location selection failed (%s)", exc)
        return False

    def _scrape_search(
        self,
        page: Page,
        context: BrowserContext,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        api_products: list[Product] = []

        def _emit(msg: str) -> None:
            if on_progress is not None:
                on_progress(list(api_products), msg)

        def _handle_response(response: Response) -> None:
            if API_SEARCH_MARKER not in response.url or response.status != 200:
                return
            try:
                parsed = parse_blinkit_search_payload(response.json())
                if parsed:
                    api_products.extend(parsed)
                    _emit(f"Intercepted Blinkit API ({len(api_products)} items)")
            except Exception as exc:  # noqa: BLE001
                logger.debug("[blinkit] Failed to parse XHR %s: %s", response.url, exc)

        page.on("response", _handle_response)

        target_url = SEARCH_URL_TEMPLATE.format(query=quote_plus(query))
        _emit("Opening Blinkit search page...")
        page.goto(target_url, wait_until="domcontentloaded", timeout=35_000)
        page.wait_for_timeout(4_000)

        title = page.title() or ""
        if "just a moment" in title.lower():
            raise RuntimeError("Blinkit gated by Cloudflare security verification")

        loc_query = self.config.location_query or self.config.pincode
        if loc_query:
            _emit(f"Setting Blinkit location ({loc_query})...")
            pre_loc_items = list(api_products)
            applied = self._apply_location(page, loc_query, on_select=api_products.clear)
            if applied and not api_products and pre_loc_items:
                api_products.extend(pre_loc_items)

        for page_idx in range(2, self.config.max_pages + 1):
            prev = len(api_products)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.85)")
            human_delay(1.5, 2.3)
            if len(api_products) == prev:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                human_delay(1.2, 2.0)
            _emit(f"Scrolled page {page_idx}/{self.config.max_pages} ({len(api_products)} items)")

        if not api_products:
            raise RuntimeError("Blinkit returned 0 products (may be blocked or unserviceable)")

        deduped = {p.product_id: p for p in api_products}
        logger.info("[blinkit] Extracted %d unique products", len(deduped))
        return list(deduped.values())
