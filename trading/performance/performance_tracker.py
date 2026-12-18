# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Performance Tracker

Calculates, stores, and reports trading performance metrics.
Processes closed trade data to compute win rate, profit factor,
average R:R, Sharpe ratio (simplified), max consecutive losses,
and more. Saves daily snapshots to the database.

This is a service class used BY agents — NOT a BaseAgent subclass.
"""

import logging
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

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
from database.models import DailyPerformanceRecord
from database.repositories import DatabaseManager

logger = logging.getLogger(__name__)


class PerformanceTracker:
    """
    Service class that records completed trades, calculates
    performance metrics, and maintains daily performance snapshots.

    Subscriptions:
        POSITION_CLOSED -> record the completed trade

    Published Events:
        (None — metrics are stored in DB, queried by agents/dashboard)

    Usage::

        tracker = PerformanceTracker()
        tracker.initialize()

        tracker.record_trade({
            "symbol": "EURUSD", "direction": "BUY",
            "lot_size": 0.1, "entry_price": 1.0850,
            "exit_price": 1.0920, "pnl": 70.0,
            "pnl_pips": 70.0, "strategy": "trend_follow",
        })

        report = tracker.get_performance_report(period_days=30)
    """

    _instance: Optional["PerformanceTracker"] = None

    def __new__(cls) -> "PerformanceTracker":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._bus: EventBus = get_event_bus()
        self._state: SystemStateManager = get_state_manager()
        self._db: DatabaseManager = DatabaseManager()

        # Cache of recent trades for fast metric calculation
        self._recent_trades: List[Dict[str, Any]] = []
        self._max_recent_trades: int = 500

        logger.info("PerformanceTracker initialized")

    # ─── Initialization ────────────────────────────────────────────

    def initialize(self) -> None:
        """Subscribe to relevant event types."""
        self._bus.subscribe(EventType.POSITION_CLOSED, self._handle_event)
        logger.info("PerformanceTracker subscribed to events")

    def shutdown(self) -> None:
        """Unsubscribe from all events."""
        self._bus.unsubscribe(EventType.POSITION_CLOSED, self._handle_event)
        self._recent_trades.clear()
        logger.info("PerformanceTracker shut down")

    # ─── Record Trade ──────────────────────────────────────────────

    def record_trade(self, trade_data: Dict[str, Any]) -> Optional[int]:
        """
        Record a completed trade to the database and local cache.

        Args:
            trade_data: Dict with trade details:
                - symbol, direction, lot_size
                - entry_price, exit_price, sl, tp
                - pnl, pnl_pips
                - strategy, magic_number
                - open_time, close_time
                - comment

        Returns:
            Database row ID if successful, None otherwise.
        """
        try:
            # Extract fields with defaults
            trade_id = self._db.insert_trade(
                symbol=trade_data.get("symbol", ""),
                direction=trade_data.get("direction", "BUY"),
                lot_size=trade_data.get("lot_size", 0.0),
                entry_price=trade_data.get("entry_price"),
                sl=trade_data.get("sl"),
                tp=trade_data.get("tp"),
                exit_price=trade_data.get("exit_price"),
                pnl=trade_data.get("pnl", 0.0),
                pnl_pips=trade_data.get("pnl_pips", 0.0),
                status=trade_data.get("status", "CLOSED"),
                strategy=trade_data.get("strategy", ""),
                magic_number=trade_data.get("magic_number", 0),
                open_time=trade_data.get("open_time"),
                close_time=trade_data.get("close_time"),
                comment=trade_data.get("comment", ""),
            )

            # Add to local cache
            trade_data["id"] = trade_id
            trade_data["recorded_at"] = datetime.utcnow().isoformat()
            self._recent_trades.append(trade_data)

            # Trim cache
            if len(self._recent_trades) > self._max_recent_trades:
                self._recent_trades = self._recent_trades[-self._max_recent_trades:]

            logger.info(
                "Trade recorded: id=%d %s %s pnl=%.2f pips=%.1f [%s]",
                trade_id,
                trade_data.get("symbol", ""),
                trade_data.get("direction", ""),
                trade_data.get("pnl", 0.0),
                trade_data.get("pnl_pips", 0.0),
                trade_data.get("strategy", ""),
            )
            return trade_id

        except Exception as e:
            logger.error("Failed to record trade: %s", e)
            return None

    # ─── Daily Summary Calculation ────────────────────────────────

    def calculate_daily_summary(self) -> Optional[DailyPerformanceRecord]:
        """
        Calculate today's performance summary from DB trades.

        Returns:
            DailyPerformanceRecord for today, or None if no trades.
        """
        today = datetime.utcnow().strftime("%Y-%m-%d")

        try:
            trades = self._db.get_trades_by_date_range(
                start_date=today,
                end_date=today,
            )
        except Exception as e:
            logger.error("Failed to fetch today's trades: %s", e)
            return None

        if not trades:
            return None

        total = len(trades)
        wins = sum(1 for t in trades if t.pnl and t.pnl > 0)
        losses = sum(1 for t in trades if t.pnl and t.pnl < 0)
        total_pnl = sum(t.pnl for t in trades if t.pnl)
        total_pnl_pips = sum(t.pnl_pips for t in trades if t.pnl_pips)

        win_rate = (wins / total * 100.0) if total > 0 else 0.0

        # Calculate R:R for trades that have entry and SL
        rr_values: List[float] = []
        for t in trades:
            if t.entry_price and t.sl and t.tp and t.entry_price > 0:
                risk = abs(t.entry_price - t.sl)
                reward = abs(t.tp - t.entry_price)
                if risk > 0:
                    rr_values.append(reward / risk)

        avg_rr = (sum(rr_values) / len(rr_values)) if rr_values else 0.0

        # Calculate max drawdown for today
        max_dd = self._calculate_intraday_drawdown(trades)

        return DailyPerformanceRecord(
            date=today,
            total_trades=total,
            win_trades=wins,
            loss_trades=losses,
            pnl=round(total_pnl, 2),
            pnl_pips=round(total_pnl_pips, 2),
            win_rate=round(win_rate, 2),
            max_drawdown=round(max_dd, 2),
            avg_rr=round(avg_rr, 2),
            sharpe_approx=0.0,  # Computed separately
        )

    def _calculate_intraday_drawdown(
        self,
        trades: list,
    ) -> float:
        """
        Calculate the maximum intraday drawdown from a sequence of trades.

        Simulates a running equity curve from trades (using cumulative PnL)
        and finds the peak-to-trough decline.

        Args:
            trades: List of TradeRecord objects.

        Returns:
            Maximum drawdown as a positive number.
        """
        if not trades:
            return 0.0

        running_pnl = 0.0
        peak = 0.0
        max_dd = 0.0

        for t in trades:
            pnl = t.pnl if t.pnl else 0.0
            running_pnl += pnl

            if running_pnl > peak:
                peak = running_pnl

            dd = peak - running_pnl
            if dd > max_dd:
                max_dd = dd

        return max_dd

    # ─── Win Rate ──────────────────────────────────────────────────

    def calculate_win_rate(self, period_days: int = 30) -> float:
        """
        Calculate win rate percentage over the specified period.

        Args:
            period_days: Number of days to look back.

        Returns:
            Win rate as a percentage (0.0 to 100.0).
        """
        try:
            start_date = (
                datetime.utcnow() - timedelta(days=period_days)
            ).strftime("%Y-%m-%d")

            trades = self._db.get_trades_by_date_range(
                start_date=start_date,
            )

            if not trades:
                return 0.0

            wins = sum(1 for t in trades if t.pnl and t.pnl > 0)
            return round((wins / len(trades)) * 100.0, 2)

        except Exception as e:
            logger.error("calculate_win_rate error: %s", e)
            return 0.0

    # ─── Profit Factor ──────────────────────────────────────────────

    def calculate_profit_factor(self, period_days: int = 30) -> float:
        """
        Calculate profit factor (gross profit / gross loss).

        Args:
            period_days: Number of days to look back.

        Returns:
            Profit factor. Values > 1.0 mean profitable.
        """
        try:
            start_date = (
                datetime.utcnow() - timedelta(days=period_days)
            ).strftime("%Y-%m-%d")

            trades = self._db.get_trades_by_date_range(
                start_date=start_date,
            )

            if not trades:
                return 0.0

            gross_profit = sum(t.pnl for t in trades if t.pnl and t.pnl > 0)
            gross_loss = abs(sum(t.pnl for t in trades if t.pnl and t.pnl < 0))

            if gross_loss == 0:
                return float("inf") if gross_profit > 0 else 0.0

            return round(gross_profit / gross_loss, 2)

        except Exception as e:
            logger.error("calculate_profit_factor error: %s", e)
            return 0.0

    # ─── Average Risk:Reward ────────────────────────────────────────

    def calculate_avg_rr(self, period_days: int = 30) -> float:
        """
        Calculate average realized risk:reward ratio.

        For each trade, computes the realized R:R from entry/exit prices
        relative to the planned SL distance.

        Args:
            period_days: Number of days to look back.

        Returns:
            Average R:R ratio.
        """
        try:
            start_date = (
                datetime.utcnow() - timedelta(days=period_days)
            ).strftime("%Y-%m-%d")

            trades = self._db.get_trades_by_date_range(
                start_date=start_date,
            )

            if not trades:
                return 0.0

            rr_values: List[float] = []
            for t in trades:
                if t.entry_price and t.sl and t.exit_price:
                    risk = abs(t.entry_price - t.sl)
                    if risk > 0:
                        pnl_pips = t.pnl_pips if t.pnl_pips else 0.0
                        rr_values.append(pnl_pips / risk)

            if not rr_values:
                return 0.0

            return round(sum(rr_values) / len(rr_values), 2)

        except Exception as e:
            logger.error("calculate_avg_rr error: %s", e)
            return 0.0

    # ─── Sharpe Ratio (Simplified) ─────────────────────────────────

    def calculate_sharpe_approx(self, period_days: int = 30) -> float:
        """
        Calculate a simplified Sharpe ratio based on daily PnL returns.

        Uses daily performance records to compute:
            Sharpe = mean(daily_returns) / std(daily_returns)

        Returns 0.0 if insufficient data.

        Args:
            period_days: Number of days to look back.

        Returns:
            Approximate Sharpe ratio.
        """
        try:
            start_date = (
                datetime.utcnow() - timedelta(days=period_days)
            ).strftime("%Y-%m-%d")

            daily_records = self._db.get_daily_performance(
                start_date=start_date,
            )

            if len(daily_records) < 2:
                return 0.0

            daily_returns = [r.pnl for r in daily_records]

            mean_return = sum(daily_returns) / len(daily_returns)
            variance = sum((r - mean_return) ** 2 for r in daily_returns) / len(daily_returns)
            std_return = math.sqrt(variance)

            if std_return == 0:
                return 0.0

            sharpe = mean_return / std_return
            return round(sharpe, 4)

        except Exception as e:
            logger.error("calculate_sharpe_approx error: %s", e)
            return 0.0

    # ─── Max Consecutive Losses ─────────────────────────────────────

    def calculate_max_consecutive_losses(self, period_days: int = 30) -> int:
        """
        Calculate the maximum number of consecutive losing trades.

        Args:
            period_days: Number of days to look back.

        Returns:
            Maximum consecutive loss count.
        """
        try:
            start_date = (
                datetime.utcnow() - timedelta(days=period_days)
            ).strftime("%Y-%m-%d")

            trades = self._db.get_trades_by_date_range(
                start_date=start_date,
            )

            if not trades:
                return 0

            # Trades are ordered by open_time DESC, reverse for chronological
            trades = list(reversed(trades))

            max_consecutive = 0
            current_consecutive = 0

            for t in trades:
                if t.pnl and t.pnl < 0:
                    current_consecutive += 1
                    if current_consecutive > max_consecutive:
                        max_consecutive = current_consecutive
                else:
                    current_consecutive = 0

            return max_consecutive

        except Exception as e:
            logger.error("calculate_max_consecutive_losses error: %s", e)
            return 0

    # ─── Full Performance Report ───────────────────────────────────

    def get_performance_report(self, period_days: int = 30) -> Dict[str, Any]:
        """
        Generate a comprehensive performance report for the period.

        Args:
            period_days: Number of days to analyze.

        Returns:
            Dict with all performance metrics:
                - period_days, total_trades, win_trades, loss_trades
                - win_rate, profit_factor, avg_rr, sharpe_approx
                - max_consecutive_losses, total_pnl, total_pnl_pips
                - avg_pnl_per_trade, avg_pnl_per_day, trading_days
        """
        start_date = (
            datetime.utcnow() - timedelta(days=period_days)
        ).strftime("%Y-%m-%d")

        # Get DB-level summary
        try:
            db_summary = self._db.get_performance_summary(days=period_days)
        except Exception:
            db_summary = {}

        # Calculate detailed metrics
        win_rate = self.calculate_win_rate(period_days)
        profit_factor = self.calculate_profit_factor(period_days)
        avg_rr = self.calculate_avg_rr(period_days)
        sharpe = self.calculate_sharpe_approx(period_days)
        max_consec = self.calculate_max_consecutive_losses(period_days)

        # Get trade count details
        try:
            trades = self._db.get_trades_by_date_range(start_date=start_date)
            total_trades = len(trades)
            win_trades = sum(1 for t in trades if t.pnl and t.pnl > 0)
            loss_trades = sum(1 for t in trades if t.pnl and t.pnl < 0)
            total_pnl = sum(t.pnl for t in trades if t.pnl)
            total_pnl_pips = sum(t.pnl_pips for t in trades if t.pnl_pips)
        except Exception:
            total_trades = 0
            win_trades = 0
            loss_trades = 0
            total_pnl = 0.0
            total_pnl_pips = 0.0

        # Derivatives
        avg_pnl_per_trade = (total_pnl / total_trades) if total_trades > 0 else 0.0
        trading_days = db_summary.get("trading_days", 0)
        avg_pnl_per_day = (total_pnl / trading_days) if trading_days > 0 else 0.0

        return {
            "period_days": period_days,
            "start_date": start_date,
            "end_date": datetime.utcnow().strftime("%Y-%m-%d"),

            # Trade counts
            "total_trades": total_trades,
            "win_trades": win_trades,
            "loss_trades": loss_trades,
            "trading_days": trading_days,

            # Core metrics
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "avg_rr": avg_rr,
            "sharpe_approx": sharpe,
            "max_consecutive_losses": max_consec,

            # P&L
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pips": round(total_pnl_pips, 2),
            "avg_pnl_per_trade": round(avg_pnl_per_trade, 2),
            "avg_pnl_per_day": round(avg_pnl_per_day, 2),

            # DB summary overlap
            "worst_drawdown": db_summary.get("worst_drawdown", 0.0),
            "avg_win_rate_pct": db_summary.get("avg_win_rate_pct", 0.0),
        }

    # ─── Daily Snapshot ─────────────────────────────────────────────

    def save_daily_snapshot(self) -> Optional[int]:
        """
        Calculate and upsert today's daily performance snapshot to the DB.

        This should be called at the end of each trading day or
        periodically to keep daily records up to date.

        Returns:
            Database row ID if successful, None otherwise.
        """
        daily = self.calculate_daily_summary()
        if daily is None:
            logger.debug("No trades today — skipping daily snapshot")
            return None

        # Calculate Sharpe for the recent period
        sharpe = self.calculate_sharpe_approx(period_days=7)

        try:
            row_id = self._db.upsert_daily_performance(
                date=daily.date,
                total_trades=daily.total_trades,
                win_trades=daily.win_trades,
                loss_trades=daily.loss_trades,
                pnl=daily.pnl,
                pnl_pips=daily.pnl_pips,
                win_rate=daily.win_rate,
                max_drawdown=daily.max_drawdown,
                sharpe_approx=sharpe,
                avg_rr=daily.avg_rr,
            )

            logger.info(
                "Daily snapshot saved: %s trades=%d pnl=%.2f wr=%.1f%%",
                daily.date, daily.total_trades, daily.pnl, daily.win_rate,
            )
            return row_id

        except Exception as e:
            logger.error("Failed to save daily snapshot: %s", e)
            return None

    # ─── Event Handler ──────────────────────────────────────────────

    def _handle_event(self, event: Event) -> None:
        """
        Handle incoming events.

        POSITION_CLOSED: Record the completed trade and update daily stats.
        """
        try:
            if event.type == EventType.POSITION_CLOSED:
                data = event.data
                ticket = data.get("ticket")
                reason = data.get("reason", "")

                logger.debug(
                    "POSITION_CLOSED event: ticket=%d reason=%s — recording trade",
                    ticket, reason,
                )

                # Try to get trade details from position manager / MT5 history
                self._record_closed_position(data)

        except Exception as e:
            logger.error("PerformanceTracker event handler error: %s", e)

    def _record_closed_position(self, close_data: Dict[str, Any]) -> None:
        """
        Record a closed position as a trade.

        Attempts to get full trade details from the position manager's
        cache, falling back to the close event data.

        Args:
            close_data: Dict from the POSITION_CLOSED event.
        """
        ticket = close_data.get("ticket")
        reason = close_data.get("reason", "")

        try:
            # Try to look up the position from MT5 history
            trade_record = self._lookup_trade_from_history(ticket)
            if trade_record:
                self.record_trade(trade_record)
                # Update daily snapshot
                self.save_daily_snapshot()
            else:
                # Record what we have from the event
                minimal = {
                    "symbol": close_data.get("symbol", "UNKNOWN"),
                    "direction": close_data.get("direction", "BUY"),
                    "lot_size": close_data.get("volume", 0.0),
                    "entry_price": close_data.get("price_open"),
                    "exit_price": close_data.get("price_current"),
                    "pnl": close_data.get("pnl", 0.0),
                    "pnl_pips": close_data.get("pnl_pips", 0.0),
                    "strategy": close_data.get("strategy", ""),
                    "status": "CLOSED",
                    "close_time": datetime.utcnow().isoformat(),
                    "comment": f"Closed: {reason}",
                }
                self.record_trade(minimal)
                self.save_daily_snapshot()

        except Exception as e:
            logger.error("Failed to record closed position %d: %s", ticket, e)

    def _lookup_trade_from_history(
        self,
        ticket: Optional[int],
    ) -> Optional[Dict[str, Any]]:
        """
        Look up trade details from MT5 deal history.

        Args:
            ticket: Position ticket to look up.

        Returns:
            Trade data dict if found, None otherwise.
        """
        if ticket is None:
            return None

        try:
            from datetime import timedelta as td
            from trading.broker.mt5_connector import get_mt5_connector

            mt5 = get_mt5_connector()
            if not mt5.is_connected():
                return None

            # Look back 7 days for the deal
            date_to = datetime.utcnow()
            date_from = date_to - td(days=7)

            deals = mt5.get_history_deals(date_from, date_to)

            # Build a lookup by position_id for opening deals
            opening_deals: Dict[int, Dict] = {}
            for deal in deals:
                if deal.get("entry") == 0:
                    pos_id = deal.get("position_id")
                    if pos_id is not None:
                        opening_deals[pos_id] = deal

            for deal in deals:
                if deal.get("order") == ticket and deal.get("entry") == 1:
                    # This is the closing deal
                    exit_price = deal.get("price", 0.0)

                    # Try to find the corresponding opening deal
                    pos_id = deal.get("position_id")
                    entry_price = 0.0
                    if pos_id is not None and pos_id in opening_deals:
                        entry_price = opening_deals[pos_id].get("price", 0.0)
                    else:
                        logger.warning(
                            "Could not find opening deal for position %d (ticket %d); "
                            "setting entry_price=0.0",
                            pos_id, ticket,
                        )

                    # Determine original direction from the closing deal:
                    # closing SELL means original BUY, closing BUY means original SELL
                    close_direction = deal.get("direction", "")
                    original_direction = "BUY" if close_direction == "SELL" else "SELL"

                    return {
                        "symbol": deal.get("symbol", ""),
                        "direction": original_direction,
                        "lot_size": deal.get("volume", 0.0),
                        "entry_price": entry_price,
                        "exit_price": exit_price,
                        "pnl": deal.get("profit", 0.0) + deal.get("commission", 0.0) + deal.get("swap", 0.0),
                        "pnl_pips": 0.0,  # Will need symbol info to convert
                        "strategy": "",
                        "status": "CLOSED",
                        "close_time": datetime.fromtimestamp(deal.get("time", 0)).isoformat() if deal.get("time") else None,
                        "comment": deal.get("comment", ""),
                        "magic_number": deal.get("magic", 0),
                    }

        except Exception as e:
            logger.debug("Trade history lookup failed for ticket %d: %s", ticket, e)

        return None


# ─── Global singleton accessor ────────────────────────────────────

def get_performance_tracker() -> PerformanceTracker:
    return PerformanceTracker()
