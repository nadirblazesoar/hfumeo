# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Chrome Browser Manager

Manages Chrome browser lifecycle for web scraping and automation using DrissionPage.
Singleton pattern ensures only one browser instance exists.
Gracefully handles DrissionPage not being installed.
"""

import logging
import threading
from pathlib import Path
from typing import Optional

from core.config import get_config
from core.event_bus import EventBus, Event, EventType

logger = logging.getLogger(__name__)

# Lazy import flag -- checked at runtime so the module can still be imported
# even when DrissionPage is not installed.
_DRISSION_AVAILABLE = False
try:
    from DrissionPage import Chromium, ChromiumOptions
    _DRISSION_AVAILABLE = True
except ImportError:
    logger.warning("DrissionPage package not installed.  Browser features will be disabled.")


class ChromeManager:
    """
    Singleton Chrome browser manager powered by DrissionPage.

    Manages the full lifecycle of a single Chromium browser instance:
    launch, navigate, execute JS, screenshot, and close.

    Thread-safe: all browser access is protected by a reentrant lock.

    Usage::

        cm = ChromeManager()
        cm.launch()
        cm.new_tab("https://www.tradingview.com")
        cm.take_screenshot("/tmp/chart.png")
        cm.close()
    """

    _instance: Optional["ChromeManager"] = None

    def __new__(cls) -> "ChromeManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True

        self._driver: Optional[object] = None
        self._lock = threading.RLock()
        self._event_bus: Optional[EventBus] = None
        logger.info("ChromeManager initialized (DrissionPage available: %s)", _DRISSION_AVAILABLE)

    # -- Event bus (lazy) -----------------------------------------------

    def _get_event_bus(self) -> EventBus:
        """Return the global EventBus singleton (lazy import to avoid cycles)."""
        if self._event_bus is None:
            from core.event_bus import get_event_bus
            self._event_bus = get_event_bus()
        return self._event_bus

    # -- Availability -----------------------------------------------------

    @staticmethod
    def is_selenium_available() -> bool:
        """Check whether DrissionPage is importable.

        Retained for backward compatibility.
        """
        return _DRISSION_AVAILABLE

    @staticmethod
    def is_available() -> bool:
        """Check whether DrissionPage is importable."""
        return _DRISSION_AVAILABLE

    # -- Launch ----------------------------------------------------------

    def launch(self) -> Optional[object]:
        """
        Start a new Chrome browser session via DrissionPage.

        Reads configuration from ``ConfigManager.browser`` for headless
        mode, profile path, and window size.

        Returns:
            The ``Chromium`` instance, or ``None`` if DrissionPage
            is not installed or the browser fails to start.
        """
        if not _DRISSION_AVAILABLE:
            logger.error("Cannot launch Chrome: DrissionPage is not installed")
            return None

        with self._lock:
            if self._driver is not None:
                logger.warning("Chrome is already running, returning existing browser")
                return self._driver

            config = get_config()
            browser_cfg = config.browser

            if not browser_cfg.enabled:
                logger.info("Browser module is disabled in configuration")
                return None

            try:
                options = ChromiumOptions()

                # Headless mode
                if browser_cfg.headless:
                    options.set_argument("--headless")

                # Profile
                if browser_cfg.chrome_profile_path:
                    profile = Path(browser_cfg.chrome_profile_path).expanduser()
                    if profile.exists():
                        options.set_argument(f"--user-data-dir={profile}")
                        logger.info("Using Chrome profile: %s", profile)

                # Common stability arguments
                options.set_argument("--no-sandbox")
                options.set_argument("--disable-dev-shm-usage")
                options.set_argument("--disable-gpu")
                options.set_argument("--window-size=1920,1080")
                options.set_argument("--disable-notifications")
                options.set_argument("--lang=en-US")

                self._driver = Chromium(options)

                logger.info("Chrome browser launched successfully via DrissionPage (headless=%s)",
                            browser_cfg.headless)

                self._get_event_bus().publish_simple(
                    EventType.SYSTEM_STARTUP,
                    data={"component": "ChromeManager", "status": "launched"},
                    source="ChromeManager",
                )

                return self._driver

            except Exception as e:
                logger.error("Error launching Chrome via DrissionPage: %s", e, exc_info=True)
                self._driver = None
                return None

    # -- Close -----------------------------------------------------------

    def close(self) -> None:
        """
        Quit the browser safely.

        Handles the case where the browser has already been quit or
        is in an unusable state.
        """
        with self._lock:
            if self._driver is None:
                logger.debug("Chrome close called but no browser is active")
                return

            try:
                self._driver.quit()
                logger.info("Chrome browser closed successfully")
            except Exception as e:
                logger.warning("Error while closing Chrome (non-fatal): %s", e)
            finally:
                self._driver = None

    # -- Accessors -------------------------------------------------------

    def get_driver(self) -> Optional[object]:
        """Return the active ``Chromium`` browser instance or ``None``."""
        with self._lock:
            return self._driver

    def is_running(self) -> bool:
        """Check whether the browser is currently running."""
        with self._lock:
            if self._driver is None:
                return False
            try:
                # Attempt a cheap call to verify the session is alive
                _ = self._driver.url
                return True
            except Exception:
                self._driver = None
                return False

    # -- Tab management --------------------------------------------------

    def new_tab(self, url: str) -> None:
        """
        Open *url* in a new browser tab.

        Args:
            url: Fully-qualified URL to navigate to.

        Raises:
            RuntimeError: If the browser is not running.
        """
        with self._lock:
            if self._driver is None:
                raise RuntimeError("Chrome is not running. Call launch() first.")
            if not _DRISSION_AVAILABLE:
                raise RuntimeError("DrissionPage is not installed")

            try:
                self._driver.new_tab(url)
                logger.debug("Opened new tab: %s", url)
            except Exception as e:
                logger.error("Failed to open new tab '%s': %s", url, e)
                raise

    # -- Page Source ------------------------------------------------------

    def get_page_source(self, url: str) -> Optional[str]:
        """
        Navigate to *url* and return the full HTML source.

        Args:
            url: Fully-qualified URL to navigate to.

        Returns:
            HTML string of the page, or ``None`` on failure.
        """
        with self._lock:
            if self._driver is None:
                logger.error("Cannot get page source: browser is not running")
                return None
            if not _DRISSION_AVAILABLE:
                logger.error("Cannot get page source: DrissionPage is not installed")
                return None

            try:
                self._driver.get(url)
                html = self._driver.html
                logger.debug("Retrieved page source from %s (%d chars)", url, len(html))
                return html
            except Exception as e:
                logger.error("Failed to get page source for '%s': %s", url, e)
                return None

    # -- Execute JS -------------------------------------------------------

    def execute_js(self, script: str):
        """
        Execute JavaScript in the current browser tab.

        Args:
            script: JavaScript code string to execute.

        Returns:
            The result of the script execution, or ``None`` on failure.
        """
        with self._lock:
            if self._driver is None:
                logger.error("Cannot execute JS: browser is not running")
                return None
            if not _DRISSION_AVAILABLE:
                logger.error("Cannot execute JS: DrissionPage is not installed")
                return None

            try:
                result = self._driver.run_js(script)
                logger.debug("Executed JS script (%d chars)", len(script))
                return result
            except Exception as e:
                logger.error("Failed to execute JS: %s", e)
                return None

    # -- Screenshot -------------------------------------------------------

    def take_screenshot(self, path: str) -> bool:
        """
        Take a screenshot of the current page.

        Args:
            path: Absolute path where the PNG will be saved.
                  Parent directories are created automatically.

        Returns:
            ``True`` if the screenshot was saved, ``False`` otherwise.
        """
        with self._lock:
            if self._driver is None:
                logger.error("Cannot take screenshot: browser is not running")
                return False
            if not _DRISSION_AVAILABLE:
                logger.error("Cannot take screenshot: DrissionPage is not installed")
                return False

            try:
                p = Path(path)
                p.parent.mkdir(parents=True, exist_ok=True)
                self._driver.get_screenshot(path=str(p))
                logger.info("Screenshot saved: %s", p)
                return True
            except Exception as e:
                logger.error("Screenshot failed: %s", e)
                return False

    def screenshot(self, save_path: str) -> bool:
        """Alias for :meth:`take_screenshot` (backward compatibility)."""
        return self.take_screenshot(save_path)

    # -- Cleanup helper ---------------------------------------------------

    def __del__(self) -> None:
        """Attempt to close the browser on garbage collection."""
        try:
            self.close()
        except Exception:
            pass
