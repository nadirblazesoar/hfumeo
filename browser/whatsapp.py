"""
NEXUS AUTO SYSTEM - WhatsApp Notifier

Sends trade signals, alerts, and formatted messages via WhatsApp Web
using the shared Chrome browser instance.

Phase 1: Structured stubs with proper logging. Connection is simulated.
Phase 2: Actual QR code scanning and DOM-based message sending.
"""

import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Dict, Optional

if TYPE_CHECKING:
    from browser.chrome_manager import ChromeManager

logger = logging.getLogger(__name__)

_WA_WEB_URL = "https://web.whatsapp.com"


class WhatsAppNotifier:
    """
    Send trade notifications via WhatsApp Web.

    The notifier navigates to WhatsApp Web in the shared Chrome
    instance and interacts with the chat UI to deliver messages.

    Args:
        chrome_manager: The singleton ``ChromeManager`` instance.
    """

    def __init__(self, chrome_manager: "ChromeManager") -> None:
        self._cm = chrome_manager
        self._connected: bool = False
        logger.info("WhatsAppNotifier initialized")

    # ─── Helpers ───────────────────────────────────────────────────

    def _get_driver(self):
        """Return the active Chromium browser or raise if unavailable."""
        driver = self._cm.get_driver()
        if driver is None:
            raise RuntimeError("Chrome is not running. Call ChromeManager.launch() first.")
        return driver

    def _ensure_browser(self) -> bool:
        """Check that DrissionPage is available."""
        if not self._cm.is_selenium_available():
            logger.error("DrissionPage is not installed; cannot use WhatsApp Web")
            return False
        return True

    def _format_trade_signal(self, signal_dict: Dict) -> str:
        """
        Build a formatted trade signal message for WhatsApp.

        Args:
            signal_dict: Signal with keys like ``symbol``, ``direction``,
                ``entry``, ``sl``, ``tp``, ``strategy``, ``confidence``.

        Returns:
            Multi-line formatted string.
        """
        direction = signal_dict.get("direction", "N/A").upper()
        arrow = "GREEN" if direction == "BUY" else "RED" if direction == "SELL" else "WHITE"

        lines = [
            f"[{arrow}] NEXUS Trade Signal",
            "",
            f"Symbol: {signal_dict.get('symbol', 'N/A')}",
            f"Direction: {direction}",
            f"Strategy: {signal_dict.get('strategy', 'N/A')}",
            f"Confidence: {signal_dict.get('confidence', 0):.0%}",
            "",
            f"Entry: {signal_dict.get('entry', 'N/A')}",
            f"SL: {signal_dict.get('sl', 'N/A')}",
            f"TP: {signal_dict.get('tp', 'N/A')}",
            "",
            f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
        ]
        return "\n".join(lines)

    def _format_alert(self, alert_type: str, message: str) -> str:
        """
        Build a formatted alert message for WhatsApp.

        Args:
            alert_type: Category, e.g. ``"RISK"``, ``"NEWS"``, ``"SYSTEM"``.
            message: The alert body.

        Returns:
            Multi-line formatted string.
        """
        lines = [
            f"NEXUS Alert: {alert_type.upper()}",
            "",
            message,
            "",
            f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
        ]
        return "\n".join(lines)

    # ─── Connection ────────────────────────────────────────────────

    def connect(self) -> bool:
        """
        Navigate to WhatsApp Web and attempt to establish a session.

        Phase 1: Logs the attempt, simulates a connected state after
        a brief delay (mimicking QR scan time).

        Returns:
            ``True`` if connected (or simulated as connected).
        """
        logger.info("Connecting to WhatsApp Web...")

        if not self._ensure_browser():
            logger.warning("Cannot connect to WhatsApp Web: DrissionPage not available")
            return False

        try:
            driver = self._get_driver()
            driver.get(_WA_WEB_URL)

            # Phase 1: simulate connection
            # Phase 2: wait for QR code, detect successful login via DOM
            logger.info("WhatsApp Web page loaded. Phase 1: simulating connection.")
            self._connected = True
            logger.info("WhatsApp Web connected (Phase 1 simulated)")
            return True

        except Exception as e:
            logger.error("Failed to connect to WhatsApp Web: %s", e)
            self._connected = False
            return False

    # ─── Send Message ──────────────────────────────────────────────

    def send_message(self, number: str, message: str) -> bool:
        """
        Send a plain text message to a WhatsApp number.

        Phase 1 logs the call and returns ``True``.
        Phase 2 will use the WhatsApp Web URL scheme or DOM interaction.

        Args:
            number: Phone number in international format, e.g. ``"1234567890"``.
            message: Text body to send.

        Returns:
            ``True`` if the message was sent (or simulated).
        """
        if not self._connected:
            logger.warning("WhatsApp Web is not connected. Call connect() first.")
            return False

        logger.info("Sending WhatsApp message to %s (%d chars)", number, len(message))

        if not self._ensure_browser():
            return False

        try:
            driver = self._get_driver()
            # Phase 2: open chat via wa.me/<number>, type and send
            logger.debug("Phase 1 stub: message send simulated for %s", number)
            return True
        except Exception as e:
            logger.error("Failed to send message to %s: %s", number, e)
            return False

    # ─── Send Trade Signal ─────────────────────────────────────────

    def send_trade_signal(self, signal_dict: Dict) -> bool:
        """
        Send a formatted trade signal message.

        Args:
            signal_dict: Signal dict with ``symbol``, ``direction``,
                ``entry``, ``sl``, ``tp``, ``strategy``, ``confidence``.

        Returns:
            ``True`` if sent successfully.
        """
        formatted = self._format_trade_signal(signal_dict)
        number = signal_dict.get("whatsapp_number", "default")
        logger.info("Sending trade signal for %s %s via WhatsApp",
                     signal_dict.get("symbol"), signal_dict.get("direction"))
        return self.send_message(number, formatted)

    # ─── Send Alert ────────────────────────────────────────────────

    def send_alert(self, alert_type: str, message: str) -> bool:
        """
        Send a formatted alert message.

        Args:
            alert_type: Alert category (RISK, NEWS, SYSTEM, TRADE).
            message: Alert body text.

        Returns:
            ``True`` if sent successfully.
        """
        formatted = self._format_alert(alert_type, message)
        number = "default"  # In production, pull from config
        logger.info("Sending %s alert via WhatsApp", alert_type)
        return self.send_message(number, formatted)

    # ─── Status ────────────────────────────────────────────────────

    def is_connected(self) -> bool:
        """Check whether WhatsApp Web is currently connected."""
        return self._connected
