# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Database Models

SQLite table schemas and type-safe dataclass representations.
Uses plain sqlite3 module (no SQLAlchemy dependency).
"""

import sqlite3
import logging
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ─── Enums ─────────────────────────────────────────────────────────


class TradeDirection(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class TradeStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


class SignalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    EXECUTED = "EXECUTED"


class SeverityLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


# ─── Table Creation SQL ────────────────────────────────────────────

CREATE_TRADES_TABLE = """
CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol          TEXT    NOT NULL,
    direction       TEXT    NOT NULL CHECK(direction IN ('BUY', 'SELL')),
    lot_size        REAL    NOT NULL DEFAULT 0.0,
    entry_price     REAL,
    sl              REAL,
    tp              REAL,
    exit_price      REAL,
    pnl             REAL    DEFAULT 0.0,
    pnl_pips        REAL    DEFAULT 0.0,
    status          TEXT    NOT NULL DEFAULT 'OPEN'
                        CHECK(status IN ('OPEN', 'CLOSED', 'CANCELLED')),
    strategy        TEXT    DEFAULT '',
    magic_number    INTEGER DEFAULT 0,
    open_time       TEXT,
    close_time      TEXT,
    comment         TEXT    DEFAULT ''
);
"""

CREATE_TRADES_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades(symbol);",
    "CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);",
    "CREATE INDEX IF NOT EXISTS idx_trades_open_time ON trades(open_time);",
    "CREATE INDEX IF NOT EXISTS idx_trades_strategy ON trades(strategy);",
    "CREATE INDEX IF NOT EXISTS idx_trades_magic ON trades(magic_number);",
]

CREATE_SIGNALS_TABLE = """
CREATE TABLE IF NOT EXISTS signals (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol           TEXT    NOT NULL,
    direction        TEXT    NOT NULL CHECK(direction IN ('BUY', 'SELL')),
    entry_price      REAL,
    sl               REAL,
    tp               REAL,
    strategy         TEXT    DEFAULT '',
    timeframe        TEXT    DEFAULT '',
    confidence       REAL    DEFAULT 0.0,
    status           TEXT    NOT NULL DEFAULT 'PENDING'
                         CHECK(status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED', 'EXECUTED')),
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    approved_at      TEXT,
    expired_at       TEXT,
    rejection_reason TEXT    DEFAULT ''
);
"""

CREATE_SIGNALS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_signals_symbol ON signals(symbol);",
    "CREATE INDEX IF NOT EXISTS idx_signals_status ON signals(status);",
    "CREATE INDEX IF NOT EXISTS idx_signals_created_at ON signals(created_at);",
    "CREATE INDEX IF NOT EXISTS idx_signals_strategy ON signals(strategy);",
]

CREATE_DAILY_PERFORMANCE_TABLE = """
CREATE TABLE IF NOT EXISTS daily_performance (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    date           TEXT    NOT NULL UNIQUE,
    total_trades   INTEGER DEFAULT 0,
    win_trades     INTEGER DEFAULT 0,
    loss_trades    INTEGER DEFAULT 0,
    pnl            REAL    DEFAULT 0.0,
    pnl_pips       REAL    DEFAULT 0.0,
    win_rate       REAL    DEFAULT 0.0,
    max_drawdown   REAL    DEFAULT 0.0,
    sharpe_approx  REAL    DEFAULT 0.0,
    avg_rr         REAL    DEFAULT 0.0
);
"""

CREATE_DAILY_PERFORMANCE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_daily_perf_date ON daily_performance(date);",
]

CREATE_RISK_EVENTS_TABLE = """
CREATE TABLE IF NOT EXISTS risk_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type  TEXT    NOT NULL,
    severity    TEXT    NOT NULL CHECK(severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    message     TEXT    NOT NULL DEFAULT '',
    data_json   TEXT    DEFAULT '{}',
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
"""

CREATE_RISK_EVENTS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_risk_events_type ON risk_events(event_type);",
    "CREATE INDEX IF NOT EXISTS idx_risk_events_severity ON risk_events(severity);",
    "CREATE INDEX IF NOT EXISTS idx_risk_events_created_at ON risk_events(created_at);",
]

CREATE_SYSTEM_LOGS_TABLE = """
CREATE TABLE IF NOT EXISTS system_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    level       TEXT    NOT NULL,
    source      TEXT    NOT NULL DEFAULT '',
    message     TEXT    NOT NULL DEFAULT '',
    data_json   TEXT    DEFAULT '{}',
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
"""

CREATE_SYSTEM_LOGS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_system_logs_level ON system_logs(level);",
    "CREATE INDEX IF NOT EXISTS idx_system_logs_source ON system_logs(source);",
    "CREATE INDEX IF NOT EXISTS idx_system_logs_created_at ON system_logs(created_at);",
]

CREATE_POSITIONS_SNAPSHOT_TABLE = """
CREATE TABLE IF NOT EXISTS positions_snapshot (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp    TEXT    NOT NULL,
    symbol       TEXT    NOT NULL,
    ticket       INTEGER DEFAULT 0,
    volume       REAL    DEFAULT 0.0,
    price_open   REAL,
    price_current REAL,
    sl           REAL,
    tp           REAL,
    pnl          REAL    DEFAULT 0.0,
    comment      TEXT    DEFAULT ''
);
"""

CREATE_POSITIONS_SNAPSHOT_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_positions_snapshot_timestamp ON positions_snapshot(timestamp);",
    "CREATE INDEX IF NOT EXISTS idx_positions_snapshot_symbol ON positions_snapshot(symbol);",
    "CREATE INDEX IF NOT EXISTS idx_positions_snapshot_ticket ON positions_snapshot(ticket);",
]

CREATE_MARKET_DATA_CACHE_TABLE = """
CREATE TABLE IF NOT EXISTS market_data_cache (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol      TEXT    NOT NULL,
    timeframe   TEXT    NOT NULL,
    timestamp   TEXT    NOT NULL,
    open        REAL    NOT NULL,
    high        REAL    NOT NULL,
    low         REAL    NOT NULL,
    close       REAL    NOT NULL,
    volume      REAL    DEFAULT 0
);
"""

CREATE_MARKET_DATA_CACHE_INDEXES = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_market_cache_symbol_tf_ts "
    "ON market_data_cache(symbol, timeframe, timestamp);",
    "CREATE INDEX IF NOT EXISTS idx_market_cache_timestamp ON market_data_cache(timestamp);",
]


# ─── Aggregated schema list ────────────────────────────────────────

ALL_TABLE_SCHEMAS: List[str] = [
    CREATE_TRADES_TABLE,
    CREATE_SIGNALS_TABLE,
    CREATE_DAILY_PERFORMANCE_TABLE,
    CREATE_RISK_EVENTS_TABLE,
    CREATE_SYSTEM_LOGS_TABLE,
    CREATE_POSITIONS_SNAPSHOT_TABLE,
    CREATE_MARKET_DATA_CACHE_TABLE,
]

ALL_INDEXES: List[List[str]] = [
    CREATE_TRADES_INDEXES,
    CREATE_SIGNALS_INDEXES,
    CREATE_DAILY_PERFORMANCE_INDEXES,
    CREATE_RISK_EVENTS_INDEXES,
    CREATE_SYSTEM_LOGS_INDEXES,
    CREATE_POSITIONS_SNAPSHOT_INDEXES,
    CREATE_MARKET_DATA_CACHE_INDEXES,
]


# ─── Table creation helper ─────────────────────────────────────────

def create_tables(conn: sqlite3.Connection) -> None:
    """
    Create all tables and indexes if they do not already exist.

    Args:
        conn: An open sqlite3.Connection to the database.
    """
    cursor = conn.cursor()
    for schema_sql in ALL_TABLE_SCHEMAS:
        cursor.execute(schema_sql)
    for index_group in ALL_INDEXES:
        for idx_sql in index_group:
            cursor.execute(idx_sql)
    conn.commit()
    logger.info("All database tables and indexes created/verified successfully")


# ─── Dataclass Models ──────────────────────────────────────────────

@dataclass
class TradeRecord:
    """Type-safe representation of a row in the ``trades`` table."""
    id: Optional[int] = None
    symbol: str = ""
    direction: str = "BUY"
    lot_size: float = 0.0
    entry_price: Optional[float] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    exit_price: Optional[float] = None
    pnl: float = 0.0
    pnl_pips: float = 0.0
    status: str = "OPEN"
    strategy: str = ""
    magic_number: int = 0
    open_time: Optional[str] = None
    close_time: Optional[str] = None
    comment: str = ""

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "TradeRecord":
        """Construct a TradeRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            symbol=row["symbol"],
            direction=row["direction"],
            lot_size=row["lot_size"],
            entry_price=row["entry_price"],
            sl=row["sl"],
            tp=row["tp"],
            exit_price=row["exit_price"],
            pnl=row["pnl"],
            pnl_pips=row["pnl_pips"],
            status=row["status"],
            strategy=row["strategy"],
            magic_number=row["magic_number"],
            open_time=row["open_time"],
            close_time=row["close_time"],
            comment=row["comment"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


@dataclass
class SignalRecord:
    """Type-safe representation of a row in the ``signals`` table."""
    id: Optional[int] = None
    symbol: str = ""
    direction: str = "BUY"
    entry_price: Optional[float] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    strategy: str = ""
    timeframe: str = ""
    confidence: float = 0.0
    status: str = "PENDING"
    created_at: Optional[str] = None
    approved_at: Optional[str] = None
    expired_at: Optional[str] = None
    rejection_reason: str = ""

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "SignalRecord":
        """Construct a SignalRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            symbol=row["symbol"],
            direction=row["direction"],
            entry_price=row["entry_price"],
            sl=row["sl"],
            tp=row["tp"],
            strategy=row["strategy"],
            timeframe=row["timeframe"],
            confidence=row["confidence"],
            status=row["status"],
            created_at=row["created_at"],
            approved_at=row["approved_at"],
            expired_at=row["expired_at"],
            rejection_reason=row["rejection_reason"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


@dataclass
class DailyPerformanceRecord:
    """Type-safe representation of a row in the ``daily_performance`` table."""
    id: Optional[int] = None
    date: str = ""
    total_trades: int = 0
    win_trades: int = 0
    loss_trades: int = 0
    pnl: float = 0.0
    pnl_pips: float = 0.0
    win_rate: float = 0.0
    max_drawdown: float = 0.0
    sharpe_approx: float = 0.0
    avg_rr: float = 0.0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "DailyPerformanceRecord":
        """Construct a DailyPerformanceRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            date=row["date"],
            total_trades=row["total_trades"],
            win_trades=row["win_trades"],
            loss_trades=row["loss_trades"],
            pnl=row["pnl"],
            pnl_pips=row["pnl_pips"],
            win_rate=row["win_rate"],
            max_drawdown=row["max_drawdown"],
            sharpe_approx=row["sharpe_approx"],
            avg_rr=row["avg_rr"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


@dataclass
class RiskEventRecord:
    """Type-safe representation of a row in the ``risk_events`` table."""
    id: Optional[int] = None
    event_type: str = ""
    severity: str = "LOW"
    message: str = ""
    data_json: str = "{}"
    created_at: Optional[str] = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "RiskEventRecord":
        """Construct a RiskEventRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            event_type=row["event_type"],
            severity=row["severity"],
            message=row["message"],
            data_json=row["data_json"],
            created_at=row["created_at"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


@dataclass
class SystemLogRecord:
    """Type-safe representation of a row in the ``system_logs`` table."""
    id: Optional[int] = None
    level: str = "INFO"
    source: str = ""
    message: str = ""
    data_json: str = "{}"
    created_at: Optional[str] = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "SystemLogRecord":
        """Construct a SystemLogRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            level=row["level"],
            source=row["source"],
            message=row["message"],
            data_json=row["data_json"],
            created_at=row["created_at"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


@dataclass
class PositionSnapshotRecord:
    """Type-safe representation of a row in the ``positions_snapshot`` table."""
    id: Optional[int] = None
    timestamp: str = ""
    symbol: str = ""
    ticket: int = 0
    volume: float = 0.0
    price_open: Optional[float] = None
    price_current: Optional[float] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    pnl: float = 0.0
    comment: str = ""

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "PositionSnapshotRecord":
        """Construct a PositionSnapshotRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            timestamp=row["timestamp"],
            symbol=row["symbol"],
            ticket=row["ticket"],
            volume=row["volume"],
            price_open=row["price_open"],
            price_current=row["price_current"],
            sl=row["sl"],
            tp=row["tp"],
            pnl=row["pnl"],
            comment=row["comment"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


@dataclass
class MarketDataCacheRecord:
    """Type-safe representation of a row in the ``market_data_cache`` table."""
    id: Optional[int] = None
    symbol: str = ""
    timeframe: str = ""
    timestamp: str = ""
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    volume: float = 0.0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "MarketDataCacheRecord":
        """Construct a MarketDataCacheRecord from an sqlite3.Row."""
        return cls(
            id=row["id"],
            symbol=row["symbol"],
            timeframe=row["timeframe"],
            timestamp=row["timestamp"],
            open=row["open"],
            high=row["high"],
            low=row["low"],
            close=row["close"],
            volume=row["volume"],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dictionary."""
        from dataclasses import asdict
        return asdict(self)


# ─── Convenience map: table name -> dataclass ──────────────────────

RECORD_CLASS_MAP: Dict[str, type] = {
    "trades": TradeRecord,
    "signals": SignalRecord,
    "daily_performance": DailyPerformanceRecord,
    "risk_events": RiskEventRecord,
    "system_logs": SystemLogRecord,
    "positions_snapshot": PositionSnapshotRecord,
    "market_data_cache": MarketDataCacheRecord,
}
