"""Scraper registry and factory."""

from __future__ import annotations

from app.config import Config
from app.scrapers.base import BaseScraper
from app.scrapers.bigbasket import BigBasketScraper
from app.scrapers.blinkit import BlinkitScraper
from app.scrapers.firstcry import FirstCryScraper
from app.scrapers.funcorp import FunCorpScraper

_SCRAPER_REGISTRY: dict[str, type[BaseScraper]] = {
    "firstcry": FirstCryScraper,
    "bigbasket": BigBasketScraper,
    "funcorp": FunCorpScraper,
    "blinkit": BlinkitScraper,
}


def build_scraper(site: str, config: Config) -> BaseScraper:
    """Instantiate the scraper for a configured site name."""
    key = site.strip().lower()
    scraper_cls = _SCRAPER_REGISTRY.get(key)
    if scraper_cls is None:
        supported = ", ".join(sorted(_SCRAPER_REGISTRY))
        raise ValueError(f"Unsupported or unimplemented site {site!r}. Supported: {supported}")
    return scraper_cls(config)
