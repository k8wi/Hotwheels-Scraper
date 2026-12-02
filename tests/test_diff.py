"""Unit tests for snapshot diffing against Supabase rows."""

from app.diff import deduplicate_products, diff_products
from app.models import EventKind, Product


def _make_product(
    pid: str,
    name: str = "Hot Wheels Nissan Skyline",
    price: float | None = 179.0,
    in_stock: bool = True,
) -> Product:
    return Product(
        site="firstcry",
        product_id=pid,
        name=name,
        url=f"https://www.firstcry.com/p/{pid}",
        price=price,
        in_stock=in_stock,
        image_url="https://cdn.fcglcdn.com/p.webp",
    )


def test_no_changes_produces_no_events() -> None:
    prev = {"1": {"product_id": "1", "in_stock": True, "price": 179.0}}
    curr = [_make_product("1", in_stock=True, price=179.0)]
    assert diff_products(prev, curr) == []


def test_new_in_stock_item_triggers_new_event() -> None:
    prev = {"1": {"product_id": "1", "in_stock": True, "price": 179.0}}
    curr = [_make_product("1"), _make_product("2", in_stock=True)]
    events = diff_products(prev, curr)
    assert len(events) == 1
    assert events[0].kind == EventKind.NEW
    assert events[0].product.product_id == "2"


def test_new_out_of_stock_item_does_not_trigger_new_event() -> None:
    prev = {"1": {"product_id": "1", "in_stock": True, "price": 179.0}}
    curr = [_make_product("1"), _make_product("2", in_stock=False)]
    assert diff_products(prev, curr) == []


def test_restock_triggers_restock_event() -> None:
    prev = {"1": {"product_id": "1", "in_stock": False, "price": 179.0}}
    curr = [_make_product("1", in_stock=True)]
    events = diff_products(prev, curr)
    assert len(events) == 1
    assert events[0].kind == EventKind.RESTOCK


def test_price_drop_only_when_flag_enabled() -> None:
    prev = {"1": {"product_id": "1", "in_stock": True, "price": 549.0}}
    curr = [_make_product("1", price=499.0)]
    assert diff_products(prev, curr, alert_on_price_drop=False) == []

    events = diff_products(prev, curr, alert_on_price_drop=True)
    assert len(events) == 1
    assert events[0].kind == EventKind.PRICE_DROP
    assert events[0].old_price == 549.0
    assert events[0].new_price == 499.0


def test_deduplicate_prefers_in_stock() -> None:
    items = [_make_product("1", in_stock=False), _make_product("1", in_stock=True)]
    deduped = deduplicate_products(items)
    assert len(deduped) == 1
    assert deduped[0].in_stock is True
