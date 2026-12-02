"""Optional Telegram alert sender."""

from __future__ import annotations

import logging

import requests

from app.models import EventKind, StockEvent

logger = logging.getLogger(__name__)

_HEADER_MAP = {
    EventKind.NEW: "NEW STOCK: Hot Wheels",
    EventKind.RESTOCK: "RESTOCK: Hot Wheels",
    EventKind.PRICE_DROP: "PRICE DROP: Hot Wheels",
    EventKind.OUT_OF_STOCK: "OUT OF STOCK: Hot Wheels",
}

_SITE_DISPLAY_MAP = {
    "firstcry": "FirstCry",
    "bigbasket": "BigBasket",
    "funcorp": "FunCorp",
    "blinkit": "Blinkit",
    "zepto": "Zepto",
    "instamart": "Swiggy Instamart",
}


def format_price(price: float | None) -> str:
    if price is None:
        return "N/A"
    if float(price).is_integer():
        return f"Rs {int(price)}"
    return f"Rs {price:.2f}"


def format_event_message(event: StockEvent) -> str:
    product = event.product
    header = _HEADER_MAP[event.kind]
    site_label = _SITE_DISPLAY_MAP.get(product.site.lower(), product.site)

    price_line = f"Price: {format_price(product.price)}"
    if event.kind == EventKind.PRICE_DROP and event.old_price is not None:
        price_line += f" (was {format_price(event.old_price)})"

    return (
        f"{header}\n"
        f"Site: {site_label}\n"
        f"Item: {product.name}\n"
        f"{price_line}\n"
        f"Link: {product.url}"
    )


class Notifier:
    """Sends optional Telegram notifications when configured."""

    def __init__(self, bot_token: str, chat_id: str, timeout_seconds: float = 15.0) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.enabled = bool(bot_token) and bool(chat_id)
        self.timeout_seconds = timeout_seconds

    def send_text(self, message: str) -> bool:
        if not self.enabled:
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        resp = requests.post(
            url,
            json={"chat_id": self.chat_id, "text": message},
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        return True

    def notify_events(self, events: list[StockEvent]) -> int:
        if not self.enabled:
            return 0
        sent = 0
        for event in events:
            if event.kind == EventKind.OUT_OF_STOCK:
                continue
            try:
                if self.send_text(format_event_message(event)):
                    sent += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("Telegram send failed: %s", exc)
        return sent
