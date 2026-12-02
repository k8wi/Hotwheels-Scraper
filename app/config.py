"""Environment configuration for Hot Wheels Stock Monitor."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if not value:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from environment variables and .env."""

    supabase_url: str
    supabase_service_role_key: str
    access_token: str
    search_query: str
    pincode: str
    enabled_sites: list[str]
    headless: bool
    alert_on_price_drop: bool
    car_only_filter: bool
    max_pages: int
    refresh_cooldown_seconds: int
    site_timeout_seconds: int
    telegram_bot_token: str
    telegram_chat_id: str
    location_query: str = ""
    castings_csv_path: Path = BASE_DIR / "data" / "castings.csv"


def load_config(env_path: Path | None = None) -> Config:
    """Load configuration from .env and process environment."""
    load_dotenv(dotenv_path=env_path or (BASE_DIR / ".env"))

    raw_sites = os.getenv("ENABLED_SITES", "firstcry,funcorp,blinkit")
    enabled_sites = [s.strip().lower() for s in raw_sites.split(",") if s.strip()]

    return Config(
        supabase_url=os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
        access_token=os.getenv("ACCESS_TOKEN", "").strip(),
        search_query=os.getenv("SEARCH_QUERY", "hot wheels").strip() or "hot wheels",
        pincode=os.getenv("PINCODE", "").strip(),
        enabled_sites=enabled_sites,
        headless=_parse_bool(os.getenv("HEADLESS"), default=True),
        alert_on_price_drop=_parse_bool(os.getenv("ALERT_ON_PRICE_DROP"), default=False),
        car_only_filter=_parse_bool(os.getenv("CAR_ONLY_FILTER"), default=True),
        max_pages=max(1, _parse_int(os.getenv("MAX_PAGES"), default=3)),
        refresh_cooldown_seconds=max(0, _parse_int(os.getenv("REFRESH_COOLDOWN_SECONDS"), default=60)),
        site_timeout_seconds=max(15, _parse_int(os.getenv("SITE_TIMEOUT_SECONDS"), default=90)),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
    )
