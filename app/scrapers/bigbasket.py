"""BigBasket scraper using Playwright + XHR interception with pincode support."""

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

# All BigBasket URLs, API markers, and CSS selectors live here for easy maintenance.
BIGBASKET_ORIGIN = "https://www.bigbasket.com"
SEARCH_URL_TEMPLATE = "https://www.bigbasket.com/ps/?q={query}"
API_ENDPOINT_MARKER = "listing-svc/v2/products"

SELECTORS = {
    "location_trigger": 'button:has-text("Select Location"), [data-qa="location-picker"], header button:has-text("Delivery")',
    "location_input": 'input[placeholder*="Search for area" i], input[placeholder*="pincode" i]',
    "location_option": 'ul li button, [class*="Address"] li, [role="option"]',
    "product_card": 'li:has(a[href*="/pd/"]), div[class*="SKUDeck"]:has(a[href*="/pd/"])',
    "title_link": 'a[href*="/pd/"]',
    "image": "img",
}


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


def _normalize_url(raw_url: str | None) -> str:
    if not raw_url:
        return ""
    url = raw_url.strip()
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/"):
        return f"{BIGBASKET_ORIGIN}{url}"
    return url


def _extract_pid_from_url(url: str) -> str:
    match = re.search(r"/pd/(\d+)/", url)
    return match.group(1) if match else ""


def parse_bigbasket_api_product(item: dict[str, Any]) -> Product | None:
    """Convert one object from BigBasket's listing-svc/v2/products into a Product."""
    pid = str(item.get("id") or "").strip()
    desc = str(item.get("desc") or "").strip()
    abs_url = _normalize_url(item.get("absolute_url") or item.get("pd_url"))
    if not pid:
        pid = _extract_pid_from_url(abs_url)
    if not pid or not desc or not abs_url:
        return None

    brand_obj = item.get("brand")
    brand_name = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else ""
    if brand_name and brand_name.lower() not in desc.lower():
        full_name = f"{brand_name} {desc}"
    else:
        full_name = desc

    pricing = item.get("pricing") or {}
    discount = pricing.get("discount") or {}
    prim_price = discount.get("prim_price") or {}
    price = _parse_price(prim_price.get("sp")) or _parse_price(discount.get("mrp"))

    availability = item.get("availability") or {}
    in_stock = str(availability.get("avail_status") or "") == "001"

    images = item.get("images") or []
    image_url = None
    if images and isinstance(images[0], dict):
        image_url = _normalize_url(
            images[0].get("l") or images[0].get("m") or images[0].get("s")
        ) or None

    return Product(
        site="bigbasket",
        product_id=pid,
        name=full_name,
        url=abs_url,
        price=price,
        in_stock=in_stock,
        image_url=image_url,
    )


def parse_bigbasket_api_payload(payload: dict[str, Any]) -> list[Product]:
    """Parse BigBasket's listing-svc/v2/products JSON response into Products."""
    products: list[Product] = []
    tabs = payload.get("tabs") or []
    for tab in tabs:
        if not isinstance(tab, dict):
            continue
        pinfo = tab.get("product_info") or {}
        for item in pinfo.get("products") or []:
            if isinstance(item, dict):
                parsed = parse_bigbasket_api_product(item)
                if parsed is not None:
                    products.append(parsed)
    return products


class BigBasketScraper(BaseScraper):
    """Scraper for BigBasket India search pages with pincode selection."""

    site_name = "bigbasket"
    requires_auth = False

    def search(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        if not is_playwright_available():
            raise RuntimeError(
                "BigBasket requires Playwright/Chromium (run on Render Docker or install playwright locally)."
            )
        return self.run_in_browser(
            lambda page, ctx: self._scrape_search(page, ctx, query, on_progress=on_progress)
        )

    def _apply_pincode(self, page: Page, pincode: str) -> None:
        if not pincode:
            return
        try:
            trigger = page.locator(SELECTORS["location_trigger"]).first
            if trigger.is_visible(timeout=4_000):
                trigger.click()
                inp = page.locator(SELECTORS["location_input"]).first
                inp.wait_for(state="visible", timeout=5_000)
                inp.fill(pincode)
                human_delay(1.0, 1.8)
                option = page.locator(SELECTORS["location_option"]).first
                if option.is_visible(timeout=4_000):
                    option.click()
                    human_delay(1.0, 1.8)
                    logger.info("[bigbasket] Applied pincode %s via UI", pincode)
        except Exception as exc:  # noqa: BLE001
            logger.debug("[bigbasket] Could not apply pincode via UI (%s); continuing", exc)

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
            if API_ENDPOINT_MARKER not in response.url or response.status != 200:
                return
            try:
                parsed = parse_bigbasket_api_payload(response.json())
                if parsed:
                    api_products.extend(parsed)
                    _emit(f"Intercepted BigBasket API ({len(api_products)} items)")
            except Exception as exc:  # noqa: BLE001
                logger.debug("[bigbasket] Failed to parse XHR %s: %s", response.url, exc)

        page.on("response", _handle_response)

        if self.config.pincode:
            _emit(f"Setting BigBasket pincode {self.config.pincode}...")
            page.goto(BIGBASKET_ORIGIN, wait_until="domcontentloaded", timeout=35_000)
            human_delay(1.0, 2.0)
            self._apply_pincode(page, self.config.pincode)

        target_url = SEARCH_URL_TEMPLATE.format(query=quote_plus(query))
        _emit("Opening BigBasket search page...")
        page.goto(target_url, wait_until="domcontentloaded", timeout=40_000)
        human_delay(2.0, 3.0)

        for page_idx in range(2, self.config.max_pages + 1):
            prev = len(api_products)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.85)")
            human_delay(1.8, 2.8)
            if len(api_products) == prev:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                human_delay(1.5, 2.2)
            _emit(f"Scrolled page {page_idx}/{self.config.max_pages} ({len(api_products)} items)")

        if not api_products:
            # Fallback to DOM extraction if API response wasn't intercepted
            dom_items = self._extract_dom_fallback(page)
            if dom_items:
                return dom_items
            raise RuntimeError("BigBasket returned 0 products (may be blocked or unserviceable)")

        deduped = {p.product_id: p for p in api_products}
        return list(deduped.values())

    def _extract_dom_fallback(self, page: Page) -> list[Product]:
        cards: list[dict[str, Any]] = page.evaluate(
            """(sel) => {
                return Array.from(document.querySelectorAll(sel.product_card)).map((card) => {
                    const link = card.querySelector(sel.title_link);
                    const img = card.querySelector(sel.image);
                    const text = card.innerText || "";
                    const priceMatch = text.match(/₹\\s*([\\d,]+(?:\\.\\d+)?)/);
                    const oos = /out of stock|notify me/i.test(text);
                    return {
                        href: link ? link.getAttribute("href") : "",
                        name: (link && (link.getAttribute("title") || link.innerText)) || "",
                        price: priceMatch ? priceMatch[1] : "",
                        image: img ? (img.getAttribute("src") || img.getAttribute("data-src")) : "",
                        in_stock: !oos,
                    };
                });
            }""",
            SELECTORS,
        )
        results: list[Product] = []
        for c in cards:
            url = _normalize_url(c.get("href"))
            pid = _extract_pid_from_url(url)
            name = str(c.get("name") or "").strip()
            if not pid or not name or not url:
                continue
            results.append(
                Product(
                    site="bigbasket",
                    product_id=pid,
                    name=name,
                    url=url,
                    price=_parse_price(c.get("price")),
                    in_stock=bool(c.get("in_stock", True)),
                    image_url=_normalize_url(c.get("image")) or None,
                )
            )
        return results
