"""Filtering helpers to keep only Hot Wheels car products."""

from __future__ import annotations

import re

from app.models import Product

_HOT_WHEELS_PATTERN = re.compile(r"\bhot\s*wheels?\b", re.IGNORECASE)

_EXCLUDED_PATTERNS = [
    re.compile(r"\b(?:track|tracks|trackset|playset)\b", re.IGNORECASE),
    re.compile(r"\b(?:bike|bikes|motorcycle|scooter|skateboard|skates|bicycle|cycle)\b", re.IGNORECASE),
]

_EXCLUDED_KEYWORDS = (
    "backpack",
    "school bag",
    "sling bag",
    "duffel",
    "trolley bag",
    "pencil",
    "pouch",
    "stationery",
    "notebook",
    "diary",
    "sticker",
    "coloring",
    "colouring",
    "water bottle",
    "sipper",
    "flask",
    "lunch box",
    "tiffin",
    "mug",
    "plate",
    "bowl",
    "cutlery",
    "t-shirt",
    "tshirt",
    "tee ",
    "shirt",
    "shorts",
    "trouser",
    "pant",
    "jogger",
    "hoodie",
    "jacket",
    "sweatshirt",
    "cap",
    "sock",
    "shoe",
    "sandal",
    "slipper",
    "clog",
    "underwear",
    "brief",
    "pyjama",
    "pajama",
    "towel",
    "bedsheet",
    "pillow",
    "blanket",
    "curtain",
    "watch",
    "sunglass",
    "helmet",
    "puzzle",
    "board game",
    "card game",
    "book",
    "keychain",
    "key chain",
    "wallet",
    "umbrella",
    "raincoat",
    "gift wrap",
    "party",
    "balloon",
    "banner",
    "cake topper",
    "track builder",
    "track set",
    "play set",
    "stunt box",
    "garage",
    "launcher",
    "display case",
    "carry case",
    "storage case",
)

_CAR_HINTS = (
    "car",
    "cars",
    "die-cast",
    "diecast",
    "die cast",
    "vehicle",
    "vehicles",
    "truck",
    "racer",
    "racers",
    "speedster",
    "monster truck",
    "1:64",
    "1/64",
    "5-pack",
    "5 pack",
    "pack of 5",
    "pack of 3",
    "pack of 10",
    "pack of 20",
    "mainline",
    "car culture",
    "boulevard",
    "fast & furious",
    "fast and furious",
    "mario kart",
    "pop culture",
    "hw ",
    "assorted",
    "assortment",
    "hot wheels",
)


def is_hot_wheels_car(name: str, url: str = "") -> bool:
    """Return True if a listing appears to be a Hot Wheels car/vehicle (not merch/tracks)."""
    text = f"{name} {url}".lower()
    if not _HOT_WHEELS_PATTERN.search(text):
        return False

    name_lower = name.lower()
    if any(pat.search(name_lower) for pat in _EXCLUDED_PATTERNS):
        return False
    if any(excluded in name_lower for excluded in _EXCLUDED_KEYWORDS):
        return False

    return any(hint in name_lower for hint in _CAR_HINTS)


def filter_car_products(products: list[Product]) -> list[Product]:
    """Keep only products that look like Hot Wheels cars."""
    return [p for p in products if is_hot_wheels_car(p.name, p.url)]
