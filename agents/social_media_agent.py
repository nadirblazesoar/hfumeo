# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Social Media Agent

External data collector. Phase 1 stub with proper structure ready
for browser-based scraping in Phase 2.

Communication: ONLY via EventBus events and StateManager state.
Never imports or references other agents directly.

Phase 1: Stub that logs incoming NEWS_ALERT and CALENDAR_EVENT events.
Phase 2: Browser-based scraping of TradingView, ForexFactory, etc.

Lowest priority agent (50) since it is non-critical for trading.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from core.system_manager import BaseAgent
from core.event_bus import EventBus, Event, EventType, get_event_bus
from core.state_manager import SystemStateManager, get_state_manager

logger = logging.getLogger(__name__)


class SocialMediaAgent(BaseAgent):
    """
    External data collector agent (Phase 1: stub with structure).

    Responsibilities (Phase 1):
    - Subscribe to NEWS_ALERT and CALENDAR_EVENT events
    - Log incoming external events for monitoring
    - Provide get_sentiment_summary() stub returning neutral
    - Log that browser scraping is not yet active

    Responsibilities (Phase 2 — future):
    - Use browser automation to scrape news sites
    - Analyze social media sentiment (Twitter/X, etc.)
    - Fetch economic calendar data
    - Publish sentiment signals that strategies can consume

    This agent is lowest priority (50) since it is non-critical.
    """

    def __init__(self):
        super().__init__(name="social_media", tick_interval=60.0)

        # Browser state
        self._browser_enabled: bool = False
        self._scrape_active: bool = False

        # Incoming event tracking
        self._news_count: int = 0
        self._calendar_count: int = 0
        self._recent_news: List[Dict[str, Any]] = []
        self._max_news_history: int = 50

        # Sentiment stub data
        self._sentiment: Dict[str, str] = {}
        self._last_scrape_time: float = 0.0
        self._scrape_interval: float = 300.0  # 5 minutes between scrapes

    # ─── Lifecycle ─────────────────────────────────────────────────

    def on_start(self) -> None:
        """Subscribe to external events, log Phase 1 status."""
        self._event_bus.subscribe_many(
            [EventType.NEWS_ALERT, EventType.CALENDAR_EVENT],
            self.handle_event,
        )

        # Check if browser is enabled
        self._browser_enabled = self._config.browser.enabled

        self._logger.info(
            "SocialMediaAgent started (Phase 1 stub) — browser_enabled=%s. "
            "Browser scraping not yet active; logging external events only.",
            self._browser_enabled,
        )

    def on_stop(self) -> None:
        """Unsubscribe and log final stats."""
        self._event_bus.unsubscribe(EventType.NEWS_ALERT, self.handle_event)
        self._event_bus.unsubscribe(EventType.CALENDAR_EVENT, self.handle_event)
        self._logger.info(
            "SocialMediaAgent stopped — news=%d calendar=%d",
            self._news_count, self._calendar_count,
        )

    # ─── Periodic Tick ─────────────────────────────────────────────

    def on_tick(self) -> None:
        """
        Periodic tick every 60 seconds.
        Phase 1: Check if browser is enabled; if so, log that scraping
        is not yet implemented.
        Phase 2: Will attempt to scrape news/sentiment sources.
        """
        now = time.time()

        if self._browser_enabled and now - self._last_scrape_time >= self._scrape_interval:
            self._logger.debug(
                "SocialMediaAgent: browser enabled but scraping not yet "
                "implemented (Phase 2). Next scrape in %.0fs.",
                self._scrape_interval,
            )
            self._last_scrape_time = now

    # ─── Event Handling ────────────────────────────────────────────

    def handle_event(self, event: Event) -> None:
        """
        Log incoming external events.
        - NEWS_ALERT: log and track
        - CALENDAR_EVENT: log and track
        """
        try:
            if event.type == EventType.NEWS_ALERT:
                self._on_news_alert(event)

            elif event.type == EventType.CALENDAR_EVENT:
                self._on_calendar_event(event)

        except Exception as e:
            self._logger.error(
                "SocialMediaAgent event handler error: %s", e
            )

    def _on_news_alert(self, event: Event) -> None:
        """Handle incoming news alert — log and track."""
        data = event.data
        self._news_count += 1

        headline = data.get("headline", "")
        source = data.get("source", event.source or "unknown")
        impact = data.get("impact", "unknown")
        symbols = data.get("symbols", [])

        # Store in recent news
        news_entry = {
            "time": event.timestamp,
            "headline": headline,
            "source": source,
            "impact": impact,
            "symbols": symbols,
        }
        self._recent_news.append(news_entry)
        if len(self._recent_news) > self._max_news_history:
            self._recent_news = self._recent_news[-self._max_news_history:]

        # Update sentiment stub
        for sym in symbols:
            self._sentiment[sym] = "neutral"  # Phase 1: always neutral

        self._logger.info(
            "NEWS #%d: [%s] %s (source=%s impact=%s symbols=%s)",
            self._news_count, impact, headline[:80],
            source, impact, symbols,
        )

    def _on_calendar_event(self, event: Event) -> None:
        """Handle incoming calendar event — log and track."""
        data = event.data
        self._calendar_count += 1

        event_name = data.get("event", data.get("name", ""))
        currency = data.get("currency", "")
        impact = data.get("impact", "unknown")
        event_time = data.get("time", "")

        self._logger.info(
            "CALENDAR #%d: [%s] %s (currency=%s time=%s)",
            self._calendar_count, impact, event_name,
            currency, event_time,
        )

    # ─── Public API ────────────────────────────────────────────────

    def get_sentiment_summary(self) -> Dict[str, Any]:
        """
        Return sentiment summary (stub returning neutral for Phase 1).

        Returns:
            Dict with:
                - phase: "stub" (indicates Phase 1)
                - sentiment: per-symbol sentiment (always "neutral")
                - news_count, calendar_count
                - recent_news: list of recent news entries
                - browser_enabled, scrape_active
        """
        return {
            "phase": "stub",
            "sentiment": dict(self._sentiment) if self._sentiment else {"default": "neutral"},
            "news_count": self._news_count,
            "calendar_count": self._calendar_count,
            "recent_news_count": len(self._recent_news),
            "recent_news": self._recent_news[-10:],  # last 10 for dashboard
            "browser_enabled": self._browser_enabled,
            "scrape_active": self._scrape_active,
            "last_scrape_time": self._last_scrape_time,
        }
