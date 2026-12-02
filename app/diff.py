"""Snapshot diffing logic against Supabase product rows."""

from __future__ import annotations

from typing import Any

from app.models import EventKind, Product, StockEvent


def deduplicate_products(products: list[Product]) -> list[Product]:
    """Deduplicate products by product_id, preferring in-stock listings."""
    by_id: dict[str, Product] = {}
    for product in products:
        existing = by_id.get(product.product_id)
        if existing is None or (not existing.in_stock and product.in_stock):
            by_id[product.product_id] = product
    return list(by_id.values())


def diff_products(
    previous_by_id: dict[str, dict[str, Any]],
    current: list[Product],
    alert_on_price_drop: bool = False,
    track_out_of_stock: bool = False,
) -> list[StockEvent]:
    """Compare scraped products against previous Supabase rows and return StockEvents."""
    events: list[StockEvent] = []

    for product in deduplicate_products(current):
        prev = previous_by_id.get(product.product_id)
        if prev is None:
            if product.in_stock:
                events.append(
                    StockEvent(
                        kind=EventKind.NEW,
                        product=product,
                        new_price=product.price,
                    )
                )
            continue

        prev_in_stock = bool(prev.get("in_stock", False))
        prev_price_raw = prev.get("price")
        prev_price = float(prev_price_raw) if prev_price_raw is not None else None

        if not prev_in_stock and product.in_stock:
            events.append(
                StockEvent(
                    kind=EventKind.RESTOCK,
                    product=product,
                    old_price=prev_price,
                    new_price=product.price,
                )
            )
            continue

        if track_out_of_stock and prev_in_stock and not product.in_stock:
            events.append(
                StockEvent(
                    kind=EventKind.OUT_OF_STOCK,
                    product=product,
                    old_price=prev_price,
                    new_price=product.price,
                )
            )
            continue

        if (
            alert_on_price_drop
            and product.in_stock
            and prev_price is not None
            and product.price is not None
            and product.price < prev_price
        ):
            events.append(
                StockEvent(
                    kind=EventKind.PRICE_DROP,
                    product=product,
                    old_price=prev_price,
                    new_price=product.price,
                )
            )

    return events
