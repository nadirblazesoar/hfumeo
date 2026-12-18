# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Database Repositories

DatabaseManager handles all SQLite operations with a context-manager
pattern, parameterized queries, and comprehensive error handling.
"""

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Compute project root and database directory (self-contained, no core dependency)
_BASE_DIR = Path(__file__).resolve().parent.parent
_DATABASE_DIR = _BASE_DIR / "database"
from database.models import (
    create_tables,
    DailyPerformanceRecord,
    MarketDataCacheRecord,
    PositionSnapshotRecord,
    RiskEventRecord,
    SignalRecord,
    SystemLogRecord,
    TradeRecord,
)

logger = logging.getLogger(__name__)


# ─── Connection Context Manager ────────────────────────────────────


class DatabaseManager:
    """
    Central database manager for NEXUS AUTO SYSTEM.

    Provides typed CRUD methods for every table, a generic query
    interface, and automatic connection lifecycle management via
    Python context managers.

    Usage::

        db = DatabaseManager()
        db.initialize()

        # Insert a trade
        trade_id = db.insert_trade(
            symbol="EURUSD", direction="BUY", lot_size=0.1,
            entry_price=1.0850, sl=1.0800, tp=1.0950,
        )

        # Query open trades
        open_trades = db.get_open_trades()

        db.close()
    """

    _instance: Optional["DatabaseManager"] = None
    _initialized: bool = False

    def __new__(cls, db_path: Optional[str] = None) -> "DatabaseManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, db_path: Optional[str] = None) -> None:
        """
        Initialise the database manager.

        Args:
            db_path: Absolute path to the SQLite database file.
                      Defaults to ``<BASE_DIR>/database/nexus.db``.
        """
        if self._initialized:
            return
        self._initialized = True

        if db_path:
            self._db_path = Path(db_path)
        else:
            self._db_path = _DATABASE_DIR / "nexus.db"

        self._connection: Optional[sqlite3.Connection] = None
        logger.info("DatabaseManager initialised -- path: %s", self._db_path)

    # ─── Connection Lifecycle ─────────────────────────────────────

    @contextmanager
    def _get_connection(self) -> sqlite3.Connection:
        """
        Yield a connection with row_factory enabled.

        If the persistent connection is closed or ``None``, a new one
        is opened.  The caller does **not** need to commit -- the
        context manager handles it on success and rolls back on error.
        """
        conn: Optional[sqlite3.Connection] = None
        try:
            if self._connection is None:
                self._connection = sqlite3.connect(
                    str(self._db_path),
                    timeout=10.0,
                    check_same_thread=False,
                )
                self._connection.row_factory = sqlite3.Row
                logger.debug("Opened new database connection")
            conn = self._connection
            yield conn
            conn.commit()
        except Exception:
            if conn is not None:
                conn.rollback()
            raise

    def initialize(self) -> None:
        """
        Create tables if they do not exist and set WAL journal mode.

        Should be called once at application startup.
        """
        try:
            # Ensure parent directory exists
            self._db_path.parent.mkdir(parents=True, exist_ok=True)

            with self._get_connection() as conn:
                # Create all tables and indexes
                create_tables(conn)

                # Enable WAL mode for better concurrent read performance
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA foreign_keys=ON;")
                conn.execute("PRAGMA busy_timeout=5000;")
                conn.commit()

            logger.info("Database initialized at %s (WAL mode)", self._db_path)
        except Exception as e:
            logger.error("Failed to initialize database: %s", e)
            raise

    def close(self) -> None:
        """Close the persistent database connection."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None
            logger.info("Database connection closed")

    # ══════════════════════════════════════════════════════════════
    #  TRADES
    # ══════════════════════════════════════════════════════════════

    def insert_trade(
        self,
        symbol: str,
        direction: str,
        lot_size: float,
        entry_price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        exit_price: Optional[float] = None,
        pnl: float = 0.0,
        pnl_pips: float = 0.0,
        status: str = "OPEN",
        strategy: str = "",
        magic_number: int = 0,
        open_time: Optional[str] = None,
        close_time: Optional[str] = None,
        comment: str = "",
    ) -> int:
        """
        Insert a new trade and return its row id.

        Args:
            All fields map directly to the ``trades`` table columns.

        Returns:
            The integer primary key of the inserted row.
        """
        sql = """
            INSERT INTO trades
                (symbol, direction, lot_size, entry_price, sl, tp,
                 exit_price, pnl, pnl_pips, status, strategy,
                 magic_number, open_time, close_time, comment)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            symbol, direction, lot_size, entry_price, sl, tp,
            exit_price, pnl, pnl_pips, status, strategy,
            magic_number, open_time, close_time, comment,
        )
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                row_id = cursor.lastrowid
                logger.debug(
                    "Inserted trade id=%d %s %s lots=%.2f",
                    row_id, symbol, direction, lot_size,
                )
                return row_id or 0
        except Exception as e:
            logger.error("insert_trade failed: %s", e)
            raise

    def update_trade(
        self,
        trade_id: int,
        **fields: Any,
    ) -> bool:
        """
        Update arbitrary columns of an existing trade.

        Args:
            trade_id: Primary key of the trade to update.
            **fields: Column names and their new values.

        Returns:
            True if at least one row was updated.
        """
        if not fields:
            logger.warning("update_trade called with no fields for id=%d", trade_id)
            return False

        valid_columns = {
            "symbol", "direction", "lot_size", "entry_price", "sl",
            "tp", "exit_price", "pnl", "pnl_pips", "status", "strategy",
            "magic_number", "open_time", "close_time", "comment",
        }
        # Sanitize — only allow known columns
        updates = {k: v for k, v in fields.items() if k in valid_columns}
        if not updates:
            logger.warning(
                "update_trade: no valid columns in fields=%s", list(fields.keys())
            )
            return False

        set_clause = ", ".join(f"{col} = ?" for col in updates)
        sql = f"UPDATE trades SET {set_clause} WHERE id = ?"
        params = tuple(updates.values()) + (trade_id,)

        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                affected = cursor.rowcount
                logger.debug(
                    "Updated trade id=%d – columns=%s affected=%d",
                    trade_id, list(updates.keys()), affected,
                )
                return affected > 0
        except Exception as e:
            logger.error("update_trade failed for id=%d: %s", trade_id, e)
            raise

    def get_open_trades(self) -> List[TradeRecord]:
        """Return all trades with status = 'OPEN', ordered by open_time desc."""
        sql = """
            SELECT * FROM trades
            WHERE status = ?
            ORDER BY open_time DESC
        """
        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, ("OPEN",)).fetchall()
                return [TradeRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_open_trades failed: %s", e)
            raise

    def get_trades_by_date_range(
        self,
        start_date: str,
        end_date: str,
        symbol: Optional[str] = None,
    ) -> List[TradeRecord]:
        """
        Return trades whose open_time falls within [start_date, end_date].

        Args:
            start_date: ISO date string, e.g. "2025-01-01".
            end_date:   ISO date string (inclusive), e.g. "2025-01-31".
            symbol:     Optional filter by symbol.

        Returns:
            List of matching TradeRecord instances.
        """
        if symbol:
            sql = """
                SELECT * FROM trades
                WHERE open_time >= ? AND open_time <= ? AND symbol = ?
                ORDER BY open_time DESC
            """
            params: Tuple[Any, ...] = (start_date, end_date + "T23:59:59", symbol)
        else:
            sql = """
                SELECT * FROM trades
                WHERE open_time >= ? AND open_time <= ?
                ORDER BY open_time DESC
            """
            params = (start_date, end_date + "T23:59:59")

        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
                return [TradeRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_trades_by_date_range failed: %s", e)
            raise

    # ══════════════════════════════════════════════════════════════
    #  SIGNALS
    # ══════════════════════════════════════════════════════════════

    def insert_signal(
        self,
        symbol: str,
        direction: str,
        entry_price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        strategy: str = "",
        timeframe: str = "",
        confidence: float = 0.0,
        status: str = "PENDING",
        created_at: Optional[str] = None,
        approved_at: Optional[str] = None,
        expired_at: Optional[str] = None,
        rejection_reason: str = "",
    ) -> int:
        """
        Insert a new signal and return its row id.

        Returns:
            The integer primary key of the inserted row.
        """
        sql = """
            INSERT INTO signals
                (symbol, direction, entry_price, sl, tp,
                 strategy, timeframe, confidence, status,
                 created_at, approved_at, expired_at, rejection_reason)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        now = created_at or datetime.utcnow().isoformat()
        params = (
            symbol, direction, entry_price, sl, tp,
            strategy, timeframe, confidence, status,
            now, approved_at, expired_at, rejection_reason,
        )
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                row_id = cursor.lastrowid
                logger.debug(
                    "Inserted signal id=%d %s %s [%s]",
                    row_id, symbol, direction, strategy,
                )
                return row_id or 0
        except Exception as e:
            logger.error("insert_signal failed: %s", e)
            raise

    def update_signal(
        self,
        signal_id: int,
        **fields: Any,
    ) -> bool:
        """
        Update arbitrary columns of an existing signal.

        Returns:
            True if at least one row was updated.
        """
        if not fields:
            logger.warning("update_signal called with no fields for id=%d", signal_id)
            return False

        valid_columns = {
            "symbol", "direction", "entry_price", "sl", "tp",
            "strategy", "timeframe", "confidence", "status",
            "created_at", "approved_at", "expired_at", "rejection_reason",
        }
        updates = {k: v for k, v in fields.items() if k in valid_columns}
        if not updates:
            logger.warning(
                "update_signal: no valid columns in fields=%s", list(fields.keys())
            )
            return False

        set_clause = ", ".join(f"{col} = ?" for col in updates)
        sql = f"UPDATE signals SET {set_clause} WHERE id = ?"
        params = tuple(updates.values()) + (signal_id,)

        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                affected = cursor.rowcount
                logger.debug(
                    "Updated signal id=%d – columns=%s affected=%d",
                    signal_id, list(updates.keys()), affected,
                )
                return affected > 0
        except Exception as e:
            logger.error("update_signal failed for id=%d: %s", signal_id, e)
            raise

    def get_pending_signals(self) -> List[SignalRecord]:
        """Return all signals with status = 'PENDING', newest first."""
        sql = """
            SELECT * FROM signals
            WHERE status = ?
            ORDER BY created_at DESC
        """
        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, ("PENDING",)).fetchall()
                return [SignalRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_pending_signals failed: %s", e)
            raise

    def get_signals_by_symbol(
        self,
        symbol: str,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[SignalRecord]:
        """
        Return signals filtered by symbol and optionally by status.

        Args:
            symbol: The trading symbol to filter on.
            status: Optional status filter (e.g. "EXECUTED").
            limit:  Maximum number of rows to return.
        """
        if status:
            sql = """
                SELECT * FROM signals
                WHERE symbol = ? AND status = ?
                ORDER BY created_at DESC
                LIMIT ?
            """
            params: Tuple[Any, ...] = (symbol, status, limit)
        else:
            sql = """
                SELECT * FROM signals
                WHERE symbol = ?
                ORDER BY created_at DESC
                LIMIT ?
            """
            params = (symbol, limit)

        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
                return [SignalRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_signals_by_symbol failed for %s: %s", symbol, e)
            raise

    # ══════════════════════════════════════════════════════════════
    #  DAILY PERFORMANCE
    # ══════════════════════════════════════════════════════════════

    def upsert_daily_performance(
        self,
        date: str,
        total_trades: int = 0,
        win_trades: int = 0,
        loss_trades: int = 0,
        pnl: float = 0.0,
        pnl_pips: float = 0.0,
        win_rate: float = 0.0,
        max_drawdown: float = 0.0,
        sharpe_approx: float = 0.0,
        avg_rr: float = 0.0,
    ) -> int:
        """
        Insert or update a daily performance record (UPSERT on ``date``).

        Returns:
            The row id of the inserted/updated record.
        """
        sql = """
            INSERT INTO daily_performance
                (date, total_trades, win_trades, loss_trades,
                 pnl, pnl_pips, win_rate, max_drawdown,
                 sharpe_approx, avg_rr)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                total_trades  = excluded.total_trades,
                win_trades    = excluded.win_trades,
                loss_trades   = excluded.loss_trades,
                pnl           = excluded.pnl,
                pnl_pips      = excluded.pnl_pips,
                win_rate      = excluded.win_rate,
                max_drawdown  = excluded.max_drawdown,
                sharpe_approx = excluded.sharpe_approx,
                avg_rr        = excluded.avg_rr
        """
        params = (
            date, total_trades, win_trades, loss_trades,
            pnl, pnl_pips, win_rate, max_drawdown,
            sharpe_approx, avg_rr,
        )
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                row_id = cursor.lastrowid
                logger.debug("Upserted daily_performance for %s", date)
                return row_id or 0
        except Exception as e:
            logger.error("upsert_daily_performance failed for %s: %s", date, e)
            raise

    def get_daily_performance(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[DailyPerformanceRecord]:
        """
        Return daily performance records, optionally filtered by date range.

        Args:
            start_date: Inclusive start (ISO date).  ``None`` means no lower bound.
            end_date:   Inclusive end (ISO date).  ``None`` means no upper bound.
        """
        if start_date and end_date:
            sql = """
                SELECT * FROM daily_performance
                WHERE date >= ? AND date <= ?
                ORDER BY date ASC
            """
            params: Tuple[Any, ...] = (start_date, end_date)
        elif start_date:
            sql = "SELECT * FROM daily_performance WHERE date >= ? ORDER BY date ASC"
            params = (start_date,)
        elif end_date:
            sql = "SELECT * FROM daily_performance WHERE date <= ? ORDER BY date ASC"
            params = (end_date,)
        else:
            sql = "SELECT * FROM daily_performance ORDER BY date DESC LIMIT 90"
            params = ()

        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
                return [DailyPerformanceRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_daily_performance failed: %s", e)
            raise

    def get_performance_summary(self, days: int = 30) -> Dict[str, Any]:
        """
        Compute an aggregate performance summary over the last *days* days.

        Returns a dictionary with totals, averages, and derived metrics.
        """
        sql = """
            SELECT
                COALESCE(SUM(total_trades), 0)  AS total_trades,
                COALESCE(SUM(win_trades), 0)    AS total_wins,
                COALESCE(SUM(loss_trades), 0)   AS total_losses,
                COALESCE(SUM(pnl), 0)           AS total_pnl,
                COALESCE(SUM(pnl_pips), 0)      AS total_pnl_pips,
                COALESCE(AVG(win_rate), 0)      AS avg_win_rate,
                COALESCE(MAX(max_drawdown), 0)  AS worst_drawdown,
                COALESCE(AVG(sharpe_approx), 0) AS avg_sharpe,
                COALESCE(AVG(avg_rr), 0)        AS avg_rr,
                COUNT(*)                         AS trading_days
            FROM daily_performance
            WHERE date >= date('now', ?)
        """
        try:
            with self._get_connection() as conn:
                row = conn.execute(sql, (f"-{days} days",)).fetchone()
                if row is None:
                    return self._empty_summary(days)
                return {
                    "period_days": days,
                    "trading_days": row["trading_days"],
                    "total_trades": row["total_trades"],
                    "total_wins": row["total_wins"],
                    "total_losses": row["total_losses"],
                    "total_pnl": round(row["total_pnl"], 2),
                    "total_pnl_pips": round(row["total_pnl_pips"], 2),
                    "avg_win_rate_pct": round(row["avg_win_rate"], 2),
                    "worst_drawdown": round(row["worst_drawdown"], 2),
                    "avg_sharpe": round(row["avg_sharpe"], 4),
                    "avg_rr": round(row["avg_rr"], 4),
                }
        except Exception as e:
            logger.error("get_performance_summary failed: %s", e)
            return self._empty_summary(days)

    @staticmethod
    def _empty_summary(days: int) -> Dict[str, Any]:
        """Return a zeroed summary dict."""
        return {
            "period_days": days,
            "trading_days": 0,
            "total_trades": 0,
            "total_wins": 0,
            "total_losses": 0,
            "total_pnl": 0.0,
            "total_pnl_pips": 0.0,
            "avg_win_rate_pct": 0.0,
            "worst_drawdown": 0.0,
            "avg_sharpe": 0.0,
            "avg_rr": 0.0,
        }

    # ══════════════════════════════════════════════════════════════
    #  RISK EVENTS
    # ══════════════════════════════════════════════════════════════

    def insert_risk_event(
        self,
        event_type: str,
        severity: str = "MEDIUM",
        message: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        Insert a risk event and return its row id.

        Args:
            event_type: Free-form event type descriptor.
            severity:   One of LOW, MEDIUM, HIGH, CRITICAL.
            message:    Human-readable description.
            data:       Optional dict serialized to JSON.
        """
        sql = """
            INSERT INTO risk_events (event_type, severity, message, data_json, created_at)
            VALUES (?, ?, ?, ?, ?)
        """
        now = datetime.utcnow().isoformat()
        data_json = json.dumps(data or {}, default=str)
        params = (event_type, severity, message, data_json, now)
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                row_id = cursor.lastrowid
                logger.debug(
                    "Inserted risk_event id=%d type=%s severity=%s",
                    row_id, event_type, severity,
                )
                return row_id or 0
        except Exception as e:
            logger.error("insert_risk_event failed: %s", e)
            raise

    def get_recent_risk_events(
        self,
        limit: int = 50,
        severity: Optional[str] = None,
    ) -> List[RiskEventRecord]:
        """
        Return the most recent risk events, optionally filtered by severity.
        """
        if severity:
            sql = """
                SELECT * FROM risk_events
                WHERE severity = ?
                ORDER BY created_at DESC
                LIMIT ?
            """
            params: Tuple[Any, ...] = (severity, limit)
        else:
            sql = """
                SELECT * FROM risk_events
                ORDER BY created_at DESC
                LIMIT ?
            """
            params = (limit,)

        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
                return [RiskEventRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_recent_risk_events failed: %s", e)
            raise

    # ══════════════════════════════════════════════════════════════
    #  SYSTEM LOGS
    # ══════════════════════════════════════════════════════════════

    def insert_system_log(
        self,
        level: str,
        source: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        Insert a structured system log entry.

        Args:
            level:   DEBUG / INFO / WARNING / ERROR / CRITICAL.
            source:  Subsystem that generated the log (e.g. "RiskManager").
            message: Human-readable log message.
            data:    Optional dict serialized to JSON.

        Returns:
            The row id of the inserted record.
        """
        sql = """
            INSERT INTO system_logs (level, source, message, data_json, created_at)
            VALUES (?, ?, ?, ?, ?)
        """
        now = datetime.utcnow().isoformat()
        data_json = json.dumps(data or {}, default=str)
        params = (level, source, message, data_json, now)
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                row_id = cursor.lastrowid
                logger.debug(
                    "Inserted system_log id=%d [%s] %s: %s",
                    row_id, level, source, message[:80],
                )
                return row_id or 0
        except Exception as e:
            logger.error("insert_system_log failed: %s", e)
            raise

    def cleanup_old_logs(self, days: int = 30) -> int:
        """
        Delete system_logs older than *days* days.

        Returns:
            The number of rows deleted.
        """
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        sql = "DELETE FROM system_logs WHERE created_at < ?"
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, (cutoff,))
                deleted = cursor.rowcount
                logger.info(
                    "cleanup_old_logs: removed %d entries older than %d days",
                    deleted, days,
                )
                return deleted
        except Exception as e:
            logger.error("cleanup_old_logs failed: %s", e)
            raise

    # ══════════════════════════════════════════════════════════════
    #  POSITIONS SNAPSHOT
    # ══════════════════════════════════════════════════════════════

    def save_position_snapshot(
        self,
        positions: List[Dict[str, Any]],
        timestamp: Optional[str] = None,
    ) -> int:
        """
        Bulk-insert a list of position dictionaries as a snapshot.

        Args:
            positions: List of dicts, each with keys matching the table
                       columns (symbol, ticket, volume, price_open,
                       price_current, sl, tp, pnl, comment).
            timestamp: ISO timestamp for the snapshot.

        Returns:
            The number of rows inserted.
        """
        if not positions:
            return 0

        now = timestamp or datetime.utcnow().isoformat()
        sql = """
            INSERT INTO positions_snapshot
                (timestamp, symbol, ticket, volume, price_open,
                 price_current, sl, tp, pnl, comment)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        rows: List[Tuple[Any, ...]] = []
        for pos in positions:
            rows.append((
                now,
                pos.get("symbol", ""),
                pos.get("ticket", 0),
                pos.get("volume", 0.0),
                pos.get("price_open"),
                pos.get("price_current"),
                pos.get("sl"),
                pos.get("tp"),
                pos.get("pnl", 0.0),
                pos.get("comment", ""),
            ))

        try:
            with self._get_connection() as conn:
                conn.executemany(sql, rows)
                logger.debug("Saved %d position snapshots at %s", len(rows), now)
                return len(rows)
        except Exception as e:
            logger.error("save_position_snapshot failed: %s", e)
            raise

    def get_latest_snapshots(
        self,
        symbol: Optional[str] = None,
        limit: int = 100,
    ) -> List[PositionSnapshotRecord]:
        """
        Retrieve the most recent position snapshots.

        Args:
            symbol: Optional symbol filter.
            limit:  Maximum rows to return.
        """
        if symbol:
            sql = """
                SELECT * FROM positions_snapshot
                WHERE symbol = ?
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params: Tuple[Any, ...] = (symbol, limit)
        else:
            sql = """
                SELECT * FROM positions_snapshot
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params = (limit,)

        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
                return [PositionSnapshotRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error("get_latest_snapshots failed: %s", e)
            raise

    # ══════════════════════════════════════════════════════════════
    #  MARKET DATA CACHE
    # ══════════════════════════════════════════════════════════════

    def cache_candles(
        self,
        symbol: str,
        timeframe: str,
        candles: List[Dict[str, Any]],
    ) -> int:
        """
        Bulk-insert or replace candle data into the cache.

        Args:
            symbol:   Trading symbol (e.g. "EURUSD").
            timeframe: Chart timeframe (e.g. "H1").
            candles:  List of dicts with keys: timestamp, open, high,
                      low, close, volume.

        Returns:
            The number of rows inserted/replaced.
        """
        if not candles:
            return 0

        sql = """
            INSERT INTO market_data_cache
                (symbol, timeframe, timestamp, open, high, low, close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, timeframe, timestamp) DO UPDATE SET
                open   = excluded.open,
                high   = excluded.high,
                low    = excluded.low,
                close  = excluded.close,
                volume = excluded.volume
        """
        rows: List[Tuple[Any, ...]] = []
        for c in candles:
            rows.append((
                symbol,
                timeframe,
                c.get("timestamp", ""),
                c.get("open", 0.0),
                c.get("high", 0.0),
                c.get("low", 0.0),
                c.get("close", 0.0),
                c.get("volume", 0.0),
            ))

        try:
            with self._get_connection() as conn:
                conn.executemany(sql, rows)
                logger.debug(
                    "Cached %d candles for %s %s", len(rows), symbol, timeframe
                )
                return len(rows)
        except Exception as e:
            logger.error(
                "cache_candles failed for %s %s: %s", symbol, timeframe, e
            )
            raise

    def get_cached_candles(
        self,
        symbol: str,
        timeframe: str,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        limit: int = 1000,
    ) -> List[MarketDataCacheRecord]:
        """
        Retrieve cached candle data for a symbol/timeframe.

        Args:
            symbol:     Trading symbol.
            timeframe:  Chart timeframe.
            start_time: Optional lower bound (ISO string).
            end_time:   Optional upper bound (ISO string).
            limit:      Maximum rows to return.
        """
        if start_time and end_time:
            sql = """
                SELECT * FROM market_data_cache
                WHERE symbol = ? AND timeframe = ?
                  AND timestamp >= ? AND timestamp <= ?
                ORDER BY timestamp ASC
                LIMIT ?
            """
            params: Tuple[Any, ...] = (symbol, timeframe, start_time, end_time, limit)
        elif start_time:
            sql = """
                SELECT * FROM market_data_cache
                WHERE symbol = ? AND timeframe = ? AND timestamp >= ?
                ORDER BY timestamp ASC
                LIMIT ?
            """
            params = (symbol, timeframe, start_time, limit)
        elif end_time:
            sql = """
                SELECT * FROM market_data_cache
                WHERE symbol = ? AND timeframe = ? AND timestamp <= ?
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params = (symbol, timeframe, end_time, limit)
        else:
            sql = """
                SELECT * FROM market_data_cache
                WHERE symbol = ? AND timeframe = ?
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params = (symbol, timeframe, limit)

        try:
            with self._get_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
                return [MarketDataCacheRecord.from_row(r) for r in rows]
        except Exception as e:
            logger.error(
                "get_cached_candles failed for %s %s: %s", symbol, timeframe, e
            )
            raise

    # ══════════════════════════════════════════════════════════════
    #  GENERIC QUERY INTERFACE
    # ══════════════════════════════════════════════════════════════

    def execute_query(
        self,
        sql: str,
        params: Tuple[Any, ...] = (),
        fetch: str = "all",
    ) -> Any:
        """
        Execute an arbitrary read-only SQL query.

        Args:
            sql:   Parameterized SQL statement.
            params: Query parameters.
            fetch:  One of ``"all"``, ``"one"``, or ``"none"``.

        Returns:
            * ``"all"``  → ``List[sqlite3.Row]``
            * ``"one"``  → ``Optional[sqlite3.Row]``
            * ``"none"`` → ``None``
        """
        if fetch not in ("all", "one", "none"):
            raise ValueError(
                f"fetch must be 'all', 'one', or 'none'; got '{fetch}'"
            )

        try:
            with self._get_connection() as conn:
                cursor = conn.execute(sql, params)
                if fetch == "all":
                    return cursor.fetchall()
                elif fetch == "one":
                    return cursor.fetchone()
                return None
        except Exception as e:
            logger.error("execute_query failed: %s | sql=%s", e, sql[:200])
            raise

    def execute_many(
        self,
        sql: str,
        params_list: List[Tuple[Any, ...]],
    ) -> int:
        """
        Execute a parameterized SQL statement for multiple parameter sets.

        Args:
            sql:         Parameterized SQL statement (INSERT / UPDATE / DELETE).
            params_list: List of parameter tuples.

        Returns:
            The total number of rows affected.
        """
        if not params_list:
            return 0

        try:
            with self._get_connection() as conn:
                total = 0
                for params in params_list:
                    cursor = conn.execute(sql, params)
                    total += cursor.rowcount
                logger.debug(
                    "execute_many: %d rows affected across %d param sets",
                    total, len(params_list),
                )
                return total
        except Exception as e:
            logger.error("execute_many failed: %s | sql=%s", e, sql[:200])
            raise

    # ─── Dunder helpers ────────────────────────────────────────────

    def __repr__(self) -> str:
        return f"DatabaseManager(db_path={self._db_path!r})"


# ─── Global singleton accessor ────────────────────────────────────
def get_database_manager(db_path: Optional[str] = None) -> DatabaseManager:
    """Return the singleton DatabaseManager instance."""
    return DatabaseManager(db_path)

