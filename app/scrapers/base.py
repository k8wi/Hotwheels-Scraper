"""Base scraper interface and shared Playwright helpers."""

from __future__ import annotations

import logging
import random
import sys
import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Callable

from app.config import Config
from app.models import Product

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Page, Playwright

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

ProgressCallback = Callable[[list[Product], str], None]


def is_playwright_available() -> bool:
    """Return True if the playwright Python package is importable."""
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except ImportError:
        return False


def human_delay(min_seconds: float = 1.0, max_seconds: float = 2.5) -> None:
    """Sleep for a small random interval to avoid robotic request bursts."""
    time.sleep(random.uniform(min_seconds, max_seconds))


class BaseScraper(ABC):
    """Common interface for all site scrapers."""

    site_name: str = ""
    requires_auth: bool = False
    max_attempts: int = 3

    def __init__(self, config: Config) -> None:
        self.config = config

    @abstractmethod
    def search(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        """Run a search for `query` and return normalized Product objects."""

    def search_with_retries(
        self,
        query: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Product]:
        """Execute search() with exponential backoff up to `max_attempts`."""
        last_exc: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                return self.search(query, on_progress=on_progress)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning(
                    "[%s] Attempt %d/%d failed: %s",
                    self.site_name,
                    attempt,
                    self.max_attempts,
                    exc,
                )
                if attempt < self.max_attempts:
                    backoff = (2 ** (attempt - 1)) + random.uniform(0.4, 1.2)
                    time.sleep(backoff)

        assert last_exc is not None
        raise last_exc

    def run_in_browser(
        self,
        fn: Callable[[Page, BrowserContext], list[Product]],
        storage_state_dict: dict[str, Any] | None = None,
    ) -> list[Product]:
        """Launch Chromium with low-memory defaults; prompt cleanup on exit."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = self._launch_browser(pw)
            context = self._create_context(browser, storage_state_dict)
            page = context.new_page()
            page.set_default_timeout(30_000)
            try:
                return fn(page, context)
            finally:
                for closer in (page.close, context.close, browser.close):
                    try:
                        closer()
                    except Exception:  # noqa: BLE001
                        pass

    def _launch_browser(self, pw: Playwright) -> Browser:
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-extensions",
        ]
        try:
            return pw.chromium.launch(headless=self.config.headless, args=launch_args)
        except Exception:  # noqa: BLE001
            for channel in ("msedge", "chrome"):
                try:
                    return pw.chromium.launch(
                        channel=channel,
                        headless=self.config.headless,
                        args=launch_args,
                    )
                except Exception:  # noqa: BLE001
                    continue
            raise

    def _create_context(
        self,
        browser: Browser,
        storage_state_dict: dict[str, Any] | None,
    ) -> BrowserContext:
        platform_token = (
            "Windows NT 10.0; Win64; x64"
            if sys.platform.startswith("win")
            else "X11; Linux x86_64"
        )
        matched_ua = (
            f"Mozilla/5.0 ({platform_token}) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{browser.version} Safari/537.36"
        )
        kwargs: dict[str, Any] = {
            "user_agent": matched_ua,
            "viewport": {"width": 1366, "height": 768},
            "locale": "en-IN",
            "timezone_id": "Asia/Kolkata",
        }
        if storage_state_dict is not None:
            kwargs["storage_state"] = storage_state_dict

        context = browser.new_context(**kwargs)
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        return context
