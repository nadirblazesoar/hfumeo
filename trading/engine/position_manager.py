# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Position Manager

Tracks and manages open positions, syncing MT5 state with the
internal state manager and database. Provides position queries,
PnL updates, and exposure calculations.

This is a service class used BY agents — NOT a BaseAgent subclass.
"""

import logging
import time
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.config import get_config
from core.event_bus import (
    EventBus,
    Event,
    EventType,
    get_event_bus,
)
from core.state_manager import (
    SystemStateManager,
    get_state_manager,
)
from database.repositories import DatabaseManager
from trading.broker.mt5_connector import MT5Connector, get_mt5_connector

logger = logging.getLogger(__name__)


class PositionManager:
    """
    Service class that maintains a live view of all open positions
    by periodically syncing with MT5 and the state manager.

    Subscriptions:
        POSITION_OPENED  -> sync positions immediately
        POSITION_CLOSED  -> sync positions immediately
        POSITION_MODIFIED -> sync positions immediately

    Published Events:
        POSITION_PNL_UPDATE -> emitted when PnL changes significantly

    Usage::

        pm = PositionManager()
        pm.initialize()
        pm.sync_positions()
        positions = pm.get_all_positions()
    """

    _instance: Optional["PositionManager"] = None

    def __new__(cls) -> "PositionManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._config = get_config()
        self._bus: EventBus = get_event_bus()
        self._state: SystemStateManager = get_state_manager()
        self._db: DatabaseManager = DatabaseManager()
        self._mt5: MT5Connector = get_mt5_connector()

        # Internal position cache: ticket -> position dict
        self._positions: Dict[int, Dict[str, Any]] = {}

        # Last sync timestamp
        self._last_sync_time: float = 0.0
        self._sync_interval: float = 5.0  # seconds between automatic syncs

        logger.info("PositionManager initialized")

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types."""
        self._bus.subscribe(EventType.POSITION_OPENED, self._handle_event)
        self._bus.subscribe(EventType.POSITION_CLOSED, self._handle_event)
        self._bus.subscribe(EventType.POSITION_MODIFIED, self._handle_event)
        logger.info("PositionManager subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events and clear cache."""
        self._bus.unsubscribe(EventType.POSITION_OPENED, self._handle_event)
        self._bus.unsubscribe(EventType.POSITION_CLOSED, self._handle_event)
        self._bus.unsubscribe(EventType.POSITION_MODIFIED, self._handle_event)
        self._positions.clear()
        logger.info("PositionManager shut down")

    # ─── Sync Positions ────────────────────────────────────────────

    def sync_positions(self) -> int:
        """
        Synchronize MT5 positions with internal state and database.

        Fetches current positions from MT5, updates the internal cache,
        updates the state manager, and persists a snapshot to the DB.

        Returns:
            Number of synced positions.
        """
        if not self._mt5.is_connected():
            logger.debug("MT5 not connected — skipping position sync")
            return 0

        try:
            mt5_positions = self._mt5.get_positions()
            mt5_tickets: set = {p["ticket"] for p in mt5_positions}
            current_tickets: set = set(self._positions.keys())

            # Detect closed positions
            closed_tickets = current_tickets - mt5_tickets
            for ticket in closed_tickets:
                old_pos = self._positions.pop(ticket, {})
                self._state.remove_position(str(ticket))
                logger.info(
                    "Position closed (detected on sync): ticket=%d %s",
                    ticket, old_pos.get("symbol", "?"),
                )

            # Update or add positions
            for pos in mt5_positions:
                ticket = pos["ticket"]
                old_pnl = self._positions.get(ticket, {}).get("profit", 0.0)
                self._positions[ticket] = pos

                # Update state manager
                self._state.update_position(str(ticket), {
                    "symbol": pos["symbol"],
                    "direction": pos["direction"],
                    "volume": pos["volume"],
                    "price_open": pos["price_open"],
                    "price_current": pos["price_current"],
                    "sl": pos["sl"],
                    "tp": pos["tp"],
                    "profit": pos["profit"],
                })

                # Publish PnL update if changed significantly
                pnl_change = abs(pos["profit"] - old_pnl)
                if pnl_change > 0.01:
                    self._bus.publish_simple(
                        EventType.POSITION_PNL_UPDATE,
                        data={
                            "ticket": ticket,
                            "symbol": pos["symbol"],
                            "pnl": pos["profit"],
                            "pnl_change": pnl_change,
                        },
                        source="position_manager",
                    )

            # Persist snapshot to database
            self._save_position_snapshot()

            self._last_sync_time = time.time()
            logger.debug(
                "Position sync complete: %d open positions",
                len(self._positions),
            )
            return len(self._positions)

        except Exception as e:
            logger.error("Position sync error: %s", e)
            self._state.record_error("position_manager", str(e))
            return 0

    # ─── Position Queries ─────────────────────────────────────────

    def get_position(self, ticket: int) -> Optional[Dict[str, Any]]:
        """
        Get a single position by ticket number.

        Args:
            ticket: MT5 position ticket.

        Returns:
            Position dict if found, None otherwise.
        """
        return self._positions.get(ticket)

    def get_all_positions(self) -> Dict[int, Dict[str, Any]]:
        """
        Return all tracked open positions.

        Returns:
            Dict mapping ticket -> position data.
        """
        return dict(self._positions)

    def get_positions_by_symbol(self, symbol: str) -> List[Dict[str, Any]]:
        """
        Return all positions for a specific symbol.

        Args:
            symbol: Trading symbol (e.g. "EURUSD").

        Returns:
            List of position dicts.
        """
        return [
            pos for pos in self._positions.values()
            if pos.get("symbol") == symbol
        ]

    def get_position_count(self) -> int:
        """Return the number of open positions."""
        return len(self._positions)

    # ─── PnL Update ────────────────────────────────────────────────

    def update_pnl(self) -> Dict[str, Any]:
        """
        Update PnL for all open positions by refreshing from MT5.

        Returns:
            Summary dict with total_pnl, updated_positions.
        """
        if not self._mt5.is_connected():
            return {"total_pnl": 0.0, "updated_positions": 0}

        total_pnl = 0.0
        updated = 0

        try:
            mt5_positions = self._mt5.get_positions()
            for pos in mt5_positions:
                ticket = pos["ticket"]
                pnl = pos["profit"]
                total_pnl += pnl

                if ticket in self._positions:
                    self._positions[ticket]["profit"] = pnl
                    self._positions[ticket]["price_current"] = pos["price_current"]
                    updated += 1

                    # Update state
                    self._state.update_position(str(ticket), {
                        "profit": pnl,
                        "price_current": pos["price_current"],
                    })

        except Exception as e:
            logger.error("update_pnl error: %s", e)

        logger.debug(
            "PnL update: total=%.2f updated=%d positions",
            total_pnl, updated,
        )
        return {"total_pnl": round(total_pnl, 2), "updated_positions": updated}

    # ─── Exposure Calculation ───────────────────────────────────────

    def calculate_total_exposure(self) -> Dict[str, Any]:
        """
        Calculate total portfolio exposure across all open positions.

        Returns:
            Dict with:
                - total_lots: Total lot size across all positions.
                - total_pnl: Total unrealized P&L.
                - by_symbol: Dict mapping symbol -> {lots, pnl, count}.
                - by_direction: Dict mapping direction -> {lots, count}.
                - max_single_symbol_lots: Largest single symbol exposure.
        """
        total_lots = 0.0
        total_pnl = 0.0
        by_symbol: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "lots": 0.0, "pnl": 0.0, "count": 0,
        })
        by_direction: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "lots": 0.0, "count": 0,
        })

        for pos in self._positions.values():
            vol = pos.get("volume", 0.0)
            pnl = pos.get("profit", 0.0)
            symbol = pos.get("symbol", "")
            direction = pos.get("direction", "")

            total_lots += vol
            total_pnl += pnl

            by_symbol[symbol]["lots"] += vol
            by_symbol[symbol]["pnl"] += pnl
            by_symbol[symbol]["count"] += 1

            by_direction[direction]["lots"] += vol
            by_direction[direction]["count"] += 1

        # Find max single symbol exposure
        max_single_lots = 0.0
        max_symbol = ""
        for sym, data in by_symbol.items():
            if data["lots"] > max_single_lots:
                max_single_lots = data["lots"]
                max_symbol = sym

        return {
            "total_lots": round(total_lots, 2),
            "total_pnl": round(total_pnl, 2),
            "by_symbol": dict(by_symbol),
            "by_direction": dict(by_direction),
            "max_single_symbol_lots": round(max_single_lots, 2),
            "max_single_symbol": max_symbol,
            "position_count": len(self._positions),
        }

    # ─── Position Snapshot Persistence ──────────────────────────────

    def _save_position_snapshot(self) -> None:
        """Save current positions as a snapshot to the database."""
        if not self._positions:
            return

        try:
            positions_list = [
                {
                    "symbol": pos.get("symbol", ""),
                    "ticket": pos.get("ticket", 0),
                    "volume": pos.get("volume", 0.0),
                    "price_open": pos.get("price_open"),
                    "price_current": pos.get("price_current"),
                    "sl": pos.get("sl"),
                    "tp": pos.get("tp"),
                    "pnl": pos.get("profit", 0.0),
                    "comment": pos.get("comment", ""),
                }
                for pos in self._positions.values()
            ]
            self._db.save_position_snapshot(positions_list)
        except Exception as e:
            logger.error("Failed to save position snapshot: %s", e)

    # ─── Event Handler ──────────────────────────────────────────────

    def _handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        POSITION_OPENED:   Immediately sync to capture the new position.
        POSITION_CLOSED:   Immediately sync to remove the closed position.
        POSITION_MODIFIED: Immediately sync to update SL/TP changes.
        """
        try:
            if event.type in (
                EventType.POSITION_OPENED,
                EventType.POSITION_CLOSED,
                EventType.POSITION_MODIFIED,
            ):
                logger.debug(
                    "Position event received: %s — syncing",
                    event.type.value,
                )
                # Add small delay to let MT5 process the change
                time.sleep(0.5)
                self.sync_positions()

        except Exception as e:
            logger.error("PositionManager event handler error: %s", e)

    # ─── Utility ────────────────────────────────────────────────────

    def needs_sync(self) -> bool:
        """Return True if enough time has elapsed since the last sync."""
        return (time.time() - self._last_sync_time) >= self._sync_interval

    def get_summary(self) -> Dict[str, Any]:
        """
        Get a summary of all open positions.

        Returns:
            Dict with: count, symbols, total_lots, total_pnl.
        """
        exposure = self.calculate_total_exposure()
        return {
            "position_count": len(self._positions),
            "symbols": list(exposure["by_symbol"].keys()),
            "total_lots": exposure["total_lots"],
            "total_pnl": exposure["total_pnl"],
            "by_symbol": exposure["by_symbol"],
            "last_sync": self._last_sync_time,
        }


# ─── Global singleton accessor ────────────────────────────────────

def get_position_manager() -> PositionManager:
    return PositionManager()
