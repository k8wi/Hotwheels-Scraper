"""Unit tests for optional Telegram alert formatting."""

from app.models import EventKind, Product, StockEvent
from app.notifier import Notifier, format_event_message


def test_format_new_and_restock_messages() -> None:
    prod = Product(
        site="firstcry",
        product_id="999",
        name="Hot Wheels Porsche 911 GT3",
        url="https://www.firstcry.com/hot-wheels/999/product-detail",
        price=179.0,
        in_stock=True,
        image_url=None,
    )
    new_msg = format_event_message(StockEvent(EventKind.NEW, prod))
    restock_msg = format_event_message(StockEvent(EventKind.RESTOCK, prod))

    assert new_msg.startswith("NEW STOCK: Hot Wheels\nSite: FirstCry\n")
    assert "Price: Rs 179\n" in new_msg
    assert restock_msg.startswith("RESTOCK: Hot Wheels\nSite: FirstCry\n")


def test_notifier_suppresses_when_unconfigured() -> None:
    notifier = Notifier(bot_token="", chat_id="")
    prod = Product(
        site="firstcry",
        product_id="999",
        name="Hot Wheels Porsche 911 GT3",
        url="https://www.firstcry.com/hot-wheels/999/product-detail",
        price=179.0,
        in_stock=True,
    )
    assert notifier.notify_events([StockEvent(EventKind.NEW, prod)]) == 0
