"""Domain models for scraped products, castings, and stock events."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    """Types of stock change events persisted to Supabase."""

    NEW = "NEW"
    RESTOCK = "RESTOCK"
    PRICE_DROP = "PRICE_DROP"
    OUT_OF_STOCK = "OUT_OF_STOCK"


@dataclass
class Product:
    """Normalized product scraped from a target site."""

    site: str
    product_id: str
    name: str
    url: str
    price: float | None
    in_stock: bool
    image_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Casting:
    """Row from the castings knowledge base (DB or CSV fallback)."""

    id: int | None
    name: str
    year: int | None
    series: str | None
    is_treasure_hunt: bool
    is_super_th: bool
    car_type: str  # "real" | "fantasy"


@dataclass
class ClassificationResult:
    """Priority tier and optional matched casting for a product title."""

    tier: int  # 1 = TH/STH/Premium, 2 = mainline real/unmatched, 3 = fantasy
    casting_id: int | None
    matched_name: str | None
    is_treasure_hunt_hint: bool = False


@dataclass
class StockEvent:
    """Detected change between previous DB state and current scrape."""

    kind: EventKind
    product: Product
    old_price: float | None = None
    new_price: float | None = None
