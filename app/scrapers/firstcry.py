"""FirstCry scraper using HTTP+JSON paging API with Playwright fallback."""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus

import requests

from app.models import Product
from app.scrapers.base import (
    DEFAULT_USER_AGENT,
    BaseScraper,
    ProgressCallback,
    human_delay,
    is_playwright_available,
)

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Response

logger = logging.getLogger(__name__)

# All FirstCry URLs, XHR endpoints, and DOM selectors live here for easy maintenance.
FIRSTCRY_ORIGIN = "https://www.firstcry.com"
SEARCH_URL_TEMPLATE = "https://www.firstcry.com/search?q={query}"
IMAGE_URL_TEMPLATE = "https://cdn.fcglcdn.com/brainbees/images/products/219x265/{pid}a.webp"
SUBCAT_PAGING_URL = "https://www.firstcry.com/svcs/ProductFilter.svc/GetSubcategoryWisePagingProducts"
SEARCH_PAGING_URL = "https://www.firstcry.com/svcs/SearchResult.svc/GetSearchResultProductsPaging"

API_ENDPOINT_MARKERS = (
    "GetSubcategoryWisePagingProducts",
    "GetSubcategoryWiseFilterProducts",
    "GetSearchResultProductsPaging",
    "GetSearchResultProductsFilters",
)

SELECTORS = {
    "product_card": "#maindiv .list_block",
    "fallback_card": ".list_block:has(.li_inner_block)",
    "inner_block": ".li_inner_block",
    "title_link": ".li_txt1 a",
    "pid_holder": "[data-pid]",
    "price_sale": ".rupee .r1",
    "price_mrp": ".rupee .r2",
    "oos_badge": ".outofstockqv",
    "image": ".list_img img",
}


def _slugify_firstcry(value: str) -> str:
    """Mirror FirstCry's JS ReplaceSymbols() helper for building canonical product URLs."""
    text = value.lower()
    for old, new in (
        ("% ", "-"),
        ("%", ""),
        (" ", "-"),
        ("?", "-"),
        (":", "-"),
        (".", ""),
        ("&", "and"),
        ("+", ""),
        ("/", "-"),
        ("!", ""),
        ("'", ""),
        ("(", ""),
        (")", ""),
        ("#", ""),
        ("|", ""),
        ('"', ""),
        ("`", ""),
        ("~", ""),
        ("@", ""),
        ("=", ""),
        ("$", ""),
        ("[", ""),
        ("]", ""),
    ):
        text = text.replace(old, new)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-{2,}", "-", text)
    return text.strip("-")


def _normalize_url(raw_url: str | None) -> str:
    if not raw_url:
        return ""
    url = raw_url.strip()
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/"):
        return f"{FIRSTCRY_ORIGIN}{url}"
    return url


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


def _extract_pid_from_url(url: str) -> str:
    match = re.search(r"/(\d+)/product-detail", url)
    return match.group(1) if match else ""


def parse_firstcry_api_product(item: dict[str, Any]) -> Product | None:
    """Convert one object from FirstCry's ProductResponse.Products array into a Product."""
    pinf_id = str(item.get("PInfId") or item.get("PId") or item.get("PID") or "").strip()
    img_pid = str(item.get("PId") or item.get("PID") or pinf_id).strip()
    name = str(item.get("PNm") or item.get("Pnm") or "").strip()
    if not pinf_id or not name:
        return None

    brand_name = str(item.get("BNm") or "hot-wheels").strip()
    offer_type = str(item.get("ofrTp") or "").lower()
    if offer_type == "combooffer":
        url = f"{FIRSTCRY_ORIGIN}/combopack.aspx?proid={pinf_id}"
    else:
        url = (
            f"{FIRSTCRY_ORIGIN}/{_slugify_firstcry(brand_name)}/"
            f"{_slugify_firstcry(name)}/{pinf_id}/product-detail"
        )

    disc = _parse_price(item.get("Disc")) or 0.0
    disc_price = _parse_price(item.get("discprice"))
    mrp = _parse_price(item.get("MRP"))
    price = disc_price if (disc > 0 and disc_price is not None) else (mrp or disc_price)

    try:
        stock_count = int(float(item.get("CrntStock", 0) or 0))
    except (TypeError, ValueError):
        stock_count = 0

    image_url = IMAGE_URL_TEMPLATE.format(pid=img_pid) if img_pid else None
    return Product(
        site="firstcry",
        product_id=pinf_id,
        name=name,
        url=url,
        price=price,
        in_stock=stock_count > 0,
        image_url=image_url,
    )


def parse_firstcry_api_payload(payload: dict[str, Any]) -> list[Product]:
    """Parse FirstCry's ProductResponse JSON envelope into a list of Products."""
    raw_pr = payload.get("ProductResponse")
    if raw_pr is None:
        return []
    if isinstance(raw_pr, str):
        data = json.loads(raw_pr)
    elif isinstance(raw_pr, dict):
        data = raw_pr
    else:
        return []

    items = data.get("Products") or []
    products: list[Product] = []
    for item in items:
        if isinstance(item, dict):
            parsed = parse_firstcry_api_product(item)
            if parsed is not None:
                products.append(parsed)
    return products


def parse_firstcry_dom_items(raw_cards: list[dict[str, Any]]) -> list[Product]:
    """Normalize raw card dictionaries extracted from FirstCry's SSR DOM."""
    products: list[Product] = []
    for card in raw_cards:
        url = _normalize_url(card.get("href"))
        pid = str(card.get("pid") or "").strip() or _extract_pid_from_url(url)
        name = str(card.get("name") or "").strip()
        if not pid or not name or not url:
            continue

        price = _parse_price(card.get("sale_price")) or _parse_price(card.get("mrp"))
        image_url = _normalize_url(card.get("image_src")) or None

        products.append(
            Product(
                site="firstcry",
                product_id=pid,
                name=name,
                url=url,
                price=price,
                in_stock=bool(card.get("in_stock", False)),
                image_url=image_url,
            )
        )
    return products


def parse_firstcry_html_cards(html_text: str) -> list[Product]:
    """Fallback parser for SSR `.list_block` product cards in FirstCry HTML."""
    positions = [m.start() for m in re.finditer(r'<div[^>]*class="[^"]*list_block\b[^"]*"', html_text)]
    raw_cards: list[dict[str, Any]] = []
    for idx, pos in enumerate(positions):
        end = positions[idx + 1] if idx + 1 < len(positions) else pos + 14_000
        block = html_text[pos:min(end, pos + 14_000)]
        if "li_inner_block" not in block:
            continue

        pid_m = re.search(r'data-pid="(\d+)"', block)
        name_m = re.search(r'aria-label="([^"]+)"', block)
        href_m = re.search(r'href=[\'"]([^\'"]*/product-detail[^\'"]*)[\'"]', block)
        sale_m = re.search(r'aria-label="Sale price RS ([\d.]+)"', block)
        mrp_m = re.search(r'aria-label="Regular price RS ([\d.]+)"', block)
        img_m = re.search(r'<img[^>]+src=[\'"]([^\'"]+)[\'"]', block)
        is_oos = "outofstockqv" in block or "out of stock" in block.lower()

        raw_cards.append(
            {
                "pid": pid_m.group(1) if pid_m else "",
                "name": html_lib.unescape(name_m.group(1)) if name_m else "",
                "href": href_m.group(1) if href_m else "",
                "sale_price": sale_m.group(1) if sale_m else "",
                "mrp": mrp_m.group(1) if mrp_m else "",
                "image_src": img_m.group(1) if img_m else "",
                "in_stock": not is_oos,
            }
        )
    return parse_firstcry_dom_items(raw_cards)


def _extract_hidden_inputs(html_text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for match in re.finditer(
        r'<input[^>]*type=["\']hidden["\'][^>]*id=["\']([^"\']+)["\'][^>]*value=["\']([^"\']*)["\']',
        html_text,
        re.IGNORECASE,
    ):
        fields[match.group(1)] = match.group(2)
    return fields


class FirstCryScraper(BaseScraper):
    """Scraper for FirstCry India search/brand pages."""

    site_name = "firstcry"
    requires_auth = False

    def search(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        # Prefer lightweight HTTP+JSON for FirstCry (ideal for Render free tier).
        try:
            return self._scrape_http(query, on_progress=on_progress)
        except Exception as exc:  # noqa: BLE001
            if not is_playwright_available():
                raise
            logger.warning(
                "[firstcry] HTTP+JSON scrape failed (%s); falling back to Playwright",
                exc,
            )
            return self.run_in_browser(
                lambda page, ctx: self._scrape_search(page, ctx, query, on_progress=on_progress)
            )

    def _scrape_http(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        """Scrape FirstCry via SSR page 1 + internal JSON paging API."""
        sess = requests.Session()
        if self.config.pincode:
            sess.cookies.set("globalPincode", self.config.pincode, domain=".firstcry.com", path="/")

        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept-Language": "en-IN,en;q=0.9",
        }
        target_url = SEARCH_URL_TEMPLATE.format(query=quote_plus(query))
        if on_progress is not None:
            on_progress([], "Fetching FirstCry page 1...")

        resp = sess.get(target_url, headers=headers, timeout=20, allow_redirects=True)
        resp.raise_for_status()

        merged: dict[str, Product] = {}
        for prod in parse_firstcry_html_cards(resp.text):
            merged[prod.product_id] = prod

        if on_progress is not None:
            on_progress(list(merged.values()), f"Loaded page 1 ({len(merged)} raw items)")

        hidden = _extract_hidden_inputs(resp.text)
        cat_id = hidden.get("catid", "")
        subcat_id = hidden.get("subcatid", "")
        brand_id = hidden.get("brandid", "")
        onsale = hidden.get("onsale", "")
        search_string = hidden.get("searchstring", query)
        sort_exp = hidden.get("SortExp", "bestseller")
        page_size = int(hidden.get("PageSize", "20") or 20)

        api_headers = {
            **headers,
            "Referer": resp.url,
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
        }
        use_subcat_endpoint = bool(cat_id and brand_id)
        endpoint = SUBCAT_PAGING_URL if use_subcat_endpoint else SEARCH_PAGING_URL

        for page_no in range(1, self.config.max_pages + 1):
            params: dict[str, Any] = {
                "PageNo": page_no,
                "PageSize": page_size,
                "SortExpression": sort_exp,
                "SubCatId": subcat_id,
                "BrandId": brand_id,
                "Price": "",
                "Age": "",
                "Color": "",
                "OptionalFilter": "",
                "OutOfStock": "",
                **{f"Type{i}": "" for i in range(1, 16)},
                "combo": "",
                "discount": "",
                "searchwithincat": "",
                "ProductidQstr": "",
                "searchrank": "",
                "pmonths": "",
                "cgen": "",
                "PriceQstr": "",
                "DiscountQstr": "",
                "sorting": "",
                "Rating": "",
                "Offer": "",
                "rating": "",
                "offer": "",
                "skills": "",
                "material": "",
                "curatedcollections": "",
                "measurement": "",
                "gender": "",
                "exclude": hidden.get("exclude", ""),
                "premium": "",
                "pcode": self.config.pincode,
                "isclub": "0",
                "deliverytype": "",
                "authors": "",
                "booktype": "",
                "character": "",
                "collections": "",
                "format": "",
                "genre": "",
                "booklanguage": "",
                "publication": "",
                "skill": "",
            }
            if use_subcat_endpoint:
                params.update({"CatId": cat_id, "p": ""})
            else:
                params.update({"OnSale": onsale, "SearchString": search_string, "MasterBrand": ""})

            api_resp = sess.get(endpoint, params=params, headers=api_headers, timeout=20)
            api_resp.raise_for_status()
            page_products = parse_firstcry_api_payload(api_resp.json())
            if not page_products:
                break

            for prod in page_products:
                merged[prod.product_id] = prod

            if on_progress is not None:
                on_progress(
                    list(merged.values()),
                    f"Fetched page {page_no}/{self.config.max_pages} ({len(merged)} raw items)",
                )
            if page_no < self.config.max_pages:
                human_delay(0.8, 1.5)

        results = list(merged.values())
        if not results:
            raise RuntimeError("FirstCry returned 0 products")
        return results

    def _scrape_search(
        self,
        page: Page,
        context: BrowserContext,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        api_products: list[Product] = []
        dom_products: list[Product] = []

        def _merge_current() -> list[Product]:
            merged: dict[str, Product] = {p.product_id: p for p in dom_products}
            for prod in api_products:
                merged[prod.product_id] = prod
            return list(merged.values())

        def _emit(message: str) -> None:
            if on_progress is not None:
                on_progress(_merge_current(), message)

        def _handle_response(response: Response) -> None:
            if not any(marker in response.url for marker in API_ENDPOINT_MARKERS):
                return
            if response.status != 200:
                return
            try:
                parsed = parse_firstcry_api_payload(response.json())
                if parsed:
                    api_products.extend(parsed)
                    _emit(f"Intercepted XHR batch ({len(api_products)} API items)")
            except Exception as exc:  # noqa: BLE001
                logger.debug("[firstcry] Ignoring non-JSON XHR %s: %s", response.url, exc)

        page.on("response", _handle_response)

        if self.config.pincode:
            context.add_cookies(
                [
                    {
                        "name": "globalPincode",
                        "value": self.config.pincode,
                        "domain": ".firstcry.com",
                        "path": "/",
                    }
                ]
            )

        target_url = SEARCH_URL_TEMPLATE.format(query=quote_plus(query))
        _emit("Opening FirstCry search page...")
        page.goto(target_url, wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_selector(SELECTORS["fallback_card"], timeout=20_000)
        human_delay(1.0, 2.0)

        dom_products = self._extract_dom_products(page)
        _emit(f"Loaded page 1 ({len(dom_products)} items)")

        for page_idx in range(2, self.config.max_pages + 1):
            prev_count = len(api_products)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.85)")
            human_delay(1.5, 2.5)
            if len(api_products) == prev_count:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                human_delay(1.2, 2.0)
            _emit(f"Scrolled page {page_idx}/{self.config.max_pages}")

        return _merge_current()

    def _extract_dom_products(self, page: Page) -> list[Product]:
        raw_cards: list[dict[str, Any]] = page.evaluate(
            """(sel) => {
                let cards = Array.from(document.querySelectorAll(sel.product_card));
                if (cards.length === 0) {
                    cards = Array.from(document.querySelectorAll(sel.fallback_card));
                }
                return cards.map((card) => {
                    const inner = card.querySelector(sel.inner_block);
                    const link = card.querySelector(sel.title_link);
                    const pidEl = card.querySelector(sel.pid_holder);
                    const saleEl = card.querySelector(sel.price_sale);
                    const mrpEl = card.querySelector(sel.price_mrp);
                    const imgEl = card.querySelector(sel.image);
                    const oosEl = card.querySelector(sel.oos_badge);
                    const oosText = (card.innerText || "").toLowerCase().includes("out of stock");

                    return {
                        pid: pidEl ? pidEl.getAttribute("data-pid") : "",
                        name: (inner && inner.getAttribute("aria-label"))
                              || (link && link.getAttribute("title"))
                              || (link && link.textContent)
                              || "",
                        href: link ? link.getAttribute("href") : "",
                        sale_price: saleEl ? saleEl.textContent : "",
                        mrp: mrpEl ? mrpEl.textContent : "",
                        image_src: imgEl ? (imgEl.getAttribute("src") || imgEl.getAttribute("data-src")) : "",
                        in_stock: !oosEl && !oosText,
                    };
                });
            }""",
            SELECTORS,
        )
        return parse_firstcry_dom_items(raw_cards)
