# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - MetaTrader 5 Connector

Wraps the MetaTrader5 Python API in a singleton service class.
Handles connection lifecycle, account queries, order execution,
and market data retrieval. Gracefully degrades when MT5 is not installed.
"""

import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from core.config import get_config
from core.state_manager import (
    ConnectionState,
    SystemStateManager,
    get_state_manager,
)

logger = logging.getLogger(__name__)

# ─── Lazy MT5 import guard ────────────────────────────────────────

_MT5_AVAILABLE = False
_MT5_MODULE = None

try:
    import MetaTrader5 as _mt5
    _MT5_AVAILABLE = True
    _MT5_MODULE = _mt5
    logger.info("MetaTrader5 Python package imported successfully")
except ImportError:
    logger.warning(
        "MetaTrader5 Python package not installed. "
        "MT5Connector will operate in degraded mode (returns empty/None)."
    )


# ─── Timeframe mapping helpers ────────────────────────────────────

_TIMEFRAME_MAP: Dict[str, Any] = {}  # populated lazily after MT5 import

if _MT5_AVAILABLE:
    _TIMEFRAME_MAP = {
        "M1": _mt5.TIMEFRAME_M1,
        "M5": _mt5.TIMEFRAME_M5,
        "M15": _mt5.TIMEFRAME_M15,
        "M30": _mt5.TIMEFRAME_M30,
        "H1": _mt5.TIMEFRAME_H1,
        "H4": _mt5.TIMEFRAME_H4,
        "D1": _mt5.TIMEFRAME_D1,
        "W1": _mt5.TIMEFRAME_W1,
        "MN1": _mt5.TIMEFRAME_MN1,
    }


def _mt5_timeframe(tf_str: str) -> Any:
    """Convert a timeframe string (e.g. 'H1') to the MT5 enum constant."""
    if not _MT5_AVAILABLE:
        return None
    return _TIMEFRAME_MAP.get(tf_str.upper())


# ══════════════════════════════════════════════════════════════════
#  MT5 CONNECTOR
# ══════════════════════════════════════════════════════════════════

class MT5Connector:
    """
    Singleton wrapper around the MetaTrader5 Python library.

    Responsibilities:
    - Connect / disconnect from the MT5 terminal
    - Retrieve account info, positions, history, symbols
    - Send and modify orders
    - Fetch ticks and candles
    - Gracefully handle missing MT5 installation

    Usage::

        mt5 = MT5Connector()
        mt5.connect()
        info = mt5.get_account_info()
        mt5.disconnect()
    """

    _instance: Optional["MT5Connector"] = None

    def __new__(cls) -> "MT5Connector":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._config = get_config()
        self._state: SystemStateManager = get_state_manager()
        self._connection_state: ConnectionState = ConnectionState.DISCONNECTED
        self._last_connect_time: Optional[float] = None
        self._mt5 = _MT5_MODULE
        logger.info("MT5Connector initialized (MT5 available: %s)", _MT5_AVAILABLE)

    # ─── Connection Lifecycle ──────────────────────────────────────

    def connect(self) -> bool:
        """
        Initialize MT5, login with configured credentials,
        and update connection state.

        Returns:
            True if connected successfully, False otherwise.
        """
        if not _MT5_AVAILABLE:
            logger.warning("MT5 not installed — skipping connect()")
            self._connection_state = ConnectionState.ERROR
            self._state.set_connection("mt5", self._connection_state)
            return False

        try:
            self._connection_state = ConnectionState.CONNECTING
            self._state.set_connection("mt5", self._connection_state)

            # Initialize the MT5 library
            if not self._mt5.initialize(
                path=self._config.mt5.path or None,
                login=self._config.mt5.login,
                password=self._config.mt5.password,
                server=self._config.mt5.server,
                timeout=self._config.mt5.timeout,
            ):
                error_code, error_msg = self._mt5.last_error()
                logger.error(
                    "MT5 initialize failed: code=%d msg=%s",
                    error_code, error_msg,
                )
                self._connection_state = ConnectionState.ERROR
                self._state.set_connection("mt5", self._connection_state)
                return False

            # Login explicitly if credentials are provided
            if self._config.mt5.login > 0:
                if not self._mt5.login(
                    login=self._config.mt5.login,
                    password=self._config.mt5.password,
                    server=self._config.mt5.server,
                ):
                    error_code, error_msg = self._mt5.last_error()
                    logger.error(
                        "MT5 login failed: code=%d msg=%s",
                        error_code, error_msg,
                    )
                    self._mt5.shutdown()
                    self._connection_state = ConnectionState.ERROR
                    self._state.set_connection("mt5", self._connection_state)
                    return False

            self._connection_state = ConnectionState.CONNECTED
            self._last_connect_time = time.time()
            self._state.set_connection("mt5", self._connection_state)

            account = self.get_account_info()
            logger.info(
                "MT5 connected: server=%s login=%d balance=%.2f",
                self._config.mt5.server,
                self._config.mt5.login,
                account.get("balance", 0),
            )
            return True

        except Exception as e:
            logger.error("MT5 connect exception: %s", e, exc_info=True)
            self._connection_state = ConnectionState.ERROR
            self._state.set_connection("mt5", self._connection_state)
            return False

    def disconnect(self) -> None:
        """Shutdown the MT5 connection."""
        if not _MT5_AVAILABLE:
            logger.warning("MT5 not installed — skipping disconnect()")
            return

        try:
            self._mt5.shutdown()
            logger.info("MT5 disconnected")
        except Exception as e:
            logger.error("MT5 disconnect error: %s", e)
        finally:
            self._connection_state = ConnectionState.DISCONNECTED
            self._state.set_connection("mt5", self._connection_state)
            self._last_connect_time = None

    def get_state(self) -> ConnectionState:
        """Return the current MT5 connection state."""
        return self._connection_state

    def is_connected(self) -> bool:
        """Return True if MT5 is connected."""
        return self._connection_state == ConnectionState.CONNECTED

    # ─── Account Info ─────────────────────────────────────────────

    def get_account_info(self) -> Dict[str, Any]:
        """
        Retrieve account information from MT5.

        Returns:
            Dict with keys: balance, equity, margin, free_margin,
            leverage, profit, currency, login, server.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            logger.debug("MT5 not connected — returning empty account info")
            return {}

        try:
            info = self._mt5.account_info()
            if info is None:
                error_code, error_msg = self._mt5.last_error()
                logger.warning("MT5 account_info failed: code=%d msg=%s", error_code, error_msg)
                return {}

            return {
                "balance": float(info.balance),
                "equity": float(info.equity),
                "margin": float(info.margin),
                "free_margin": float(info.margin_free),
                "margin_level": float(info.margin_level) if info.margin > 0 else 0.0,
                "leverage": int(info.leverage),
                "profit": float(info.profit),
                "currency": info.currency,
                "login": int(info.login),
                "server": info.server,
                "name": info.name,
            }
        except Exception as e:
            logger.error("get_account_info exception: %s", e)
            return {}

    # ─── Positions ─────────────────────────────────────────────────

    def get_positions(self) -> List[Dict[str, Any]]:
        """
        Retrieve all open positions from MT5.

        Returns:
            List of dicts, each with: ticket, symbol, volume,
            price_open, price_current, sl, tp, profit, comment,
            direction, magic, time.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return []

        try:
            positions = self._mt5.positions_get()
            if positions is None:
                error_code, error_msg = self._mt5.last_error()
                logger.debug("MT5 positions_get failed: code=%d msg=%s", error_code, error_msg)
                return []

            result: List[Dict[str, Any]] = []
            for pos in positions:
                result.append({
                    "ticket": int(pos.ticket),
                    "symbol": pos.symbol,
                    "volume": float(pos.volume),
                    "price_open": float(pos.price_open),
                    "price_current": float(pos.price_current),
                    "sl": float(pos.sl),
                    "tp": float(pos.tp),
                    "profit": float(pos.profit),
                    "comment": pos.comment,
                    "direction": "BUY" if pos.type == 0 else "SELL",
                    "magic": int(pos.magic),
                    "time": int(pos.time),
                    "time_update": int(pos.time_update),
                    "price_sl": float(pos.price_sl),
                    "price_tp": float(pos.price_tp),
                })
            return result
        except Exception as e:
            logger.error("get_positions exception: %s", e)
            return []

    # ─── History ───────────────────────────────────────────────────

    def get_history_deals(
        self,
        date_from: datetime,
        date_to: datetime,
    ) -> List[Dict[str, Any]]:
        """
        Retrieve historical deals within a date range.

        Args:
            date_from: Start datetime (inclusive).
            date_to:   End datetime (inclusive).

        Returns:
            List of deal dicts with: ticket, symbol, volume, price,
            profit, commission, swap, direction, comment, time,
            order, type, entry, magic.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return []

        try:
            deals = self._mt5.history_deals_get(date_from, date_to)
            if deals is None:
                error_code, error_msg = self._mt5.last_error()
                logger.debug(
                    "MT5 history_deals_get failed: code=%d msg=%s",
                    error_code, error_msg,
                )
                return []

            result: List[Dict[str, Any]] = []
            for deal in deals:
                # Determine deal direction from entry type
                direction = "BUY"
                if deal.type == 1:  # deal type sell
                    direction = "SELL"
                elif deal.entry == 1:  # deal entry out
                    direction = "CLOSE"

                result.append({
                    "ticket": int(deal.ticket),
                    "symbol": deal.symbol,
                    "volume": float(deal.volume),
                    "price": float(deal.price),
                    "profit": float(deal.profit),
                    "commission": float(deal.commission),
                    "swap": float(deal.swap),
                    "direction": direction,
                    "comment": deal.comment,
                    "time": int(deal.time),
                    "order": int(deal.order),
                    "type": int(deal.type),
                    "entry": int(deal.entry),
                    "magic": int(deal.magic),
                })
            return result
        except Exception as e:
            logger.error("get_history_deals exception: %s", e)
            return []

    # ─── Symbols ───────────────────────────────────────────────────

    def get_symbols(self) -> List[str]:
        """Return a list of all available symbol names."""
        if not _MT5_AVAILABLE or not self.is_connected():
            return []

        try:
            symbols = self._mt5.symbols_get()
            if symbols is None:
                return []
            return [s.name for s in symbols]
        except Exception as e:
            logger.error("get_symbols exception: %s", e)
            return []

    # ─── Symbol Info ──────────────────────────────────────────────

    def get_symbol_info(self, symbol: str) -> Dict[str, Any]:
        """
        Retrieve detailed symbol information.

        Args:
            symbol: Trading symbol (e.g. "EURUSD").

        Returns:
            Dict with: bid, ask, spread, digits, lot_min, lot_max,
            lot_step, point, tick_size, tick_value, trade_mode.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return {}

        try:
            tick = self._mt5.symbol_info_tick(symbol)
            info = self._mt5.symbol_info(symbol)
            if tick is None or info is None:
                return {}

            return {
                "symbol": symbol,
                "bid": float(tick.bid),
                "ask": float(tick.ask),
                "spread": float(tick.ask - tick.bid),
                "spread_points": int(round((tick.ask - tick.bid) / info.point)),
                "digits": int(info.digits),
                "lot_min": float(info.volume_min),
                "lot_max": float(info.volume_max),
                "lot_step": float(info.volume_step),
                "point": float(info.point),
                "tick_size": float(info.tick_size),
                "tick_value": float(info.trade_tick_value),
                "trade_mode": int(info.trade_mode),
                "trade_contract_size": float(info.trade_contract_size),
            }
        except Exception as e:
            logger.error("get_symbol_info exception for %s: %s", symbol, e)
            return {}

    # ─── Order Execution ───────────────────────────────────────────

    def order_send(
        self,
        symbol: str,
        volume: float,
        order_type: str,
        price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        comment: str = "",
        magic: int = 0,
    ) -> Dict[str, Any]:
        """
        Send a market or pending order to MT5.

        Args:
            symbol:    Trading symbol (e.g. "EURUSD").
            volume:    Lot size.
            order_type: "BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT",
                       "BUY_STOP", "SELL_STOP".
            price:     Entry price (None for market orders).
            sl:        Stop-loss price.
            tp:        Take-profit price.
            comment:   Order comment string.
            magic:     Magic number.

        Returns:
            Dict with: success, ticket, price, volume, comment,
            error_code, error_msg.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return {
                "success": False,
                "ticket": 0,
                "error_code": -1,
                "error_msg": "MT5 not connected",
            }

        try:
            info = self._mt5.symbol_info(symbol)
            if info is None:
                error_code, error_msg = self._mt5.last_error()
                return {
                    "success": False,
                    "ticket": 0,
                    "error_code": error_code,
                    "error_msg": f"Symbol {symbol} not found: {error_msg}",
                }

            # Normalize volume to lot step
            volume = round(
                round(volume / info.volume_step) * info.volume_step, 2
            )

            # Normalize SL/TP prices
            if sl is not None:
                sl = round(sl, info.digits)
            if tp is not None:
                tp = round(tp, info.digits)

            # Determine MT5 order type constants
            type_map = {
                "BUY": self._mt5.ORDER_TYPE_BUY,
                "SELL": self._mt5.ORDER_TYPE_SELL,
                "BUY_LIMIT": self._mt5.ORDER_TYPE_BUY_LIMIT,
                "SELL_LIMIT": self._mt5.ORDER_TYPE_SELL_LIMIT,
                "BUY_STOP": self._mt5.ORDER_TYPE_BUY_STOP,
                "SELL_STOP": self._mt5.ORDER_TYPE_SELL_STOP,
            }
            mt5_type = type_map.get(order_type.upper())
            if mt5_type is None:
                return {
                    "success": False,
                    "ticket": 0,
                    "error_code": -1,
                    "error_msg": f"Unknown order type: {order_type}",
                }

            # For market orders, use current price
            if order_type.upper() in ("BUY", "SELL"):
                tick = self._mt5.symbol_info_tick(symbol)
                if tick is None:
                    return {
                        "success": False,
                        "ticket": 0,
                        "error_code": -1,
                        "error_msg": f"Cannot get tick for {symbol}",
                    }
                if order_type.upper() == "BUY":
                    price = tick.ask
                else:
                    price = tick.bid

            if price is not None:
                price = round(price, info.digits)

            request = {
                "action": self._mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": volume,
                "type": mt5_type,
                "price": price,
                "sl": sl or 0.0,
                "tp": tp or 0.0,
                "deviation": 20,
                "magic": magic,
                "comment": comment,
                "type_time": self._mt5.ORDER_TIME_GTC,
                "type_filling": self._mt5.ORDER_FILLING_IOC,
            }

            result = self._mt5.order_send(request)

            if result is None:
                error_code, error_msg = self._mt5.last_error()
                logger.error(
                    "order_send returned None for %s %s: code=%d msg=%s",
                    symbol, order_type, error_code, error_msg,
                )
                return {
                    "success": False,
                    "ticket": 0,
                    "error_code": error_code,
                    "error_msg": error_msg,
                }

            if result.retcode != self._mt5.TRADE_RETCODE_DONE:
                logger.warning(
                    "order_send retcode=%d for %s %s vol=%.2f: %s",
                    result.retcode, symbol, order_type, volume,
                    result.comment,
                )
                return {
                    "success": False,
                    "ticket": int(result.order) if result.order else 0,
                    "price": float(result.price) if result.price else 0.0,
                    "volume": float(result.volume) if result.volume else 0.0,
                    "comment": result.comment,
                    "error_code": result.retcode,
                    "error_msg": result.comment,
                    "request_id": result.request_id,
                }

            logger.info(
                "Order filled: %s %s vol=%.2f price=%.5f ticket=%d",
                symbol, order_type, volume,
                float(result.price), int(result.order),
            )
            return {
                "success": True,
                "ticket": int(result.order) if result.order else 0,
                "price": float(result.price) if result.price else 0.0,
                "volume": float(result.volume) if result.volume else 0.0,
                "comment": result.comment,
                "error_code": result.retcode,
                "error_msg": result.comment,
                "request_id": result.request_id,
            }

        except Exception as e:
            logger.error("order_send exception for %s %s: %s", symbol, order_type, e)
            return {
                "success": False,
                "ticket": 0,
                "error_code": -1,
                "error_msg": str(e),
            }

    # ─── Order Modify ─────────────────────────────────────────────

    def order_modify(
        self,
        ticket: int,
        price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
    ) -> bool:
        """
        Modify an existing order or position.

        Args:
            ticket: Position/order ticket.
            price:  New price (for pending orders).
            sl:     New stop-loss.
            tp:     New take-profit.

        Returns:
            True if modification succeeded.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            logger.warning("MT5 not connected — cannot modify order %d", ticket)
            return False

        try:
            position = self._mt5.positions_get(ticket=ticket)
            if not position:
                logger.warning("Position %d not found for modification", ticket)
                return False

            pos = position[0]
            symbol = pos.symbol

            info = self._mt5.symbol_info(symbol)
            if info is None:
                logger.warning("Symbol info unavailable for %s", symbol)
                return False

            new_sl = round(sl, info.digits) if sl is not None else float(pos.sl)
            new_tp = round(tp, info.digits) if tp is not None else float(pos.tp)
            new_price = round(price, info.digits) if price is not None else float(pos.price_current)

            request = {
                "action": self._mt5.TRADE_ACTION_SLTP,
                "symbol": symbol,
                "position": ticket,
                "sl": new_sl,
                "tp": new_tp,
                "price": new_price,
                "deviation": 20,
            }

            result = self._mt5.order_send(request)

            if result is None:
                error_code, error_msg = self._mt5.last_error()
                logger.error(
                    "order_modify returned None for ticket %d: code=%d msg=%s",
                    ticket, error_code, error_msg,
                )
                return False

            if result.retcode != self._mt5.TRADE_RETCODE_DONE:
                logger.warning(
                    "order_modify retcode=%d for ticket %d: %s",
                    result.retcode, ticket, result.comment,
                )
                return False

            logger.info(
                "Position modified: ticket=%d sl=%.5f tp=%.5f",
                ticket, new_sl, new_tp,
            )
            return True

        except Exception as e:
            logger.error("order_modify exception for ticket %d: %s", ticket, e)
            return False

    # ─── Order Close ──────────────────────────────────────────────

    def order_close(self, ticket: int) -> bool:
        """
        Close an open position by ticket.

        Args:
            ticket: Position ticket to close.

        Returns:
            True if the position was closed successfully.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            logger.warning("MT5 not connected — cannot close ticket %d", ticket)
            return False

        try:
            position = self._mt5.positions_get(ticket=ticket)
            if not position:
                logger.warning("Position %d not found for closing", ticket)
                return False

            pos = position[0]
            symbol = pos.symbol

            info = self._mt5.symbol_info(symbol)
            if info is None:
                logger.warning("Symbol info unavailable for %s", symbol)
                return False

            tick = self._mt5.symbol_info_tick(symbol)
            if tick is None:
                logger.warning("Cannot get tick for %s", symbol)
                return False

            # Determine close type (opposite of open direction)
            if pos.type == 0:  # BUY position
                close_type = self._mt5.ORDER_TYPE_SELL
                close_price = tick.bid
            else:  # SELL position
                close_type = self._mt5.ORDER_TYPE_BUY
                close_price = tick.ask

            close_price = round(close_price, info.digits)

            request = {
                "action": self._mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "position": ticket,
                "volume": pos.volume,
                "type": close_type,
                "price": close_price,
                "deviation": 20,
                "magic": pos.magic,
                "comment": f"NEXUS close",
                "type_time": self._mt5.ORDER_TIME_GTC,
                "type_filling": self._mt5.ORDER_FILLING_IOC,
            }

            result = self._mt5.order_send(request)

            if result is None:
                error_code, error_msg = self._mt5.last_error()
                logger.error(
                    "order_close returned None for ticket %d: code=%d msg=%s",
                    ticket, error_code, error_msg,
                )
                return False

            if result.retcode != self._mt5.TRADE_RETCODE_DONE:
                logger.warning(
                    "order_close retcode=%d for ticket %d: %s",
                    result.retcode, ticket, result.comment,
                )
                return False

            logger.info(
                "Position closed: ticket=%d %s vol=%.2f price=%.5f pnl=%.2f",
                ticket, symbol, pos.volume, close_price, pos.profit,
            )
            return True

        except Exception as e:
            logger.error("order_close exception for ticket %d: %s", ticket, e)
            return False

    # ─── Ticks ──────────────────────────────────────────────────────

    def get_ticks(
        self,
        symbol: str,
        count: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Retrieve the most recent ticks for a symbol.

        Args:
            symbol: Trading symbol.
            count:  Number of ticks to retrieve.

        Returns:
            List of dicts: time, bid, ask, last, volume.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return []

        try:
            ticks = self._mt5.copy_ticks_from_pos(symbol, 0, count, self._mt5.COPY_TICKS_ALL)
            if ticks is None:
                return []

            result: List[Dict[str, Any]] = []
            for t in ticks:
                result.append({
                    "time": int(t.time),
                    "bid": float(t.bid),
                    "ask": float(t.ask),
                    "last": float(t.last),
                    "volume": int(t.volume),
                })
            return result
        except Exception as e:
            logger.error("get_ticks exception for %s: %s", symbol, e)
            return []

    # ─── Candles (OHLC) ────────────────────────────────────────────

    def get_candles(
        self,
        symbol: str,
        timeframe: str = "H1",
        count: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Retrieve the most recent OHLC candles for a symbol.

        Args:
            symbol:    Trading symbol.
            timeframe: Chart timeframe string (M1, M5, M15, M30, H1, H4, D1, W1, MN1).
            count:     Number of candles to retrieve.

        Returns:
            List of dicts: time, open, high, low, close, volume, tick_volume.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return []

        tf = _mt5_timeframe(timeframe)
        if tf is None:
            logger.warning("Unknown timeframe: %s", timeframe)
            return []

        try:
            rates = self._mt5.copy_rates_from_pos(symbol, tf, 0, count)
            if rates is None:
                return []

            result: List[Dict[str, Any]] = []
            for r in rates:
                result.append({
                    "time": int(r["time"]),
                    "open": float(r["open"]),
                    "high": float(r["high"]),
                    "low": float(r["low"]),
                    "close": float(r["close"]),
                    "volume": float(r["tick_volume"]),
                    "spread": int(r["spread"]) if "spread" in r else 0,
                    "real_volume": int(r.get("real_volume", 0)),
                })
            return result
        except Exception as e:
            logger.error("get_candles exception for %s %s: %s", symbol, timeframe, e)
            return []

    def copy_rates_from_pos(
        self,
        symbol: str,
        timeframe: str,
        start_pos: int,
        count: int,
    ) -> List[Dict[str, Any]]:
        """
        Copy OHLC rates starting from a specific position index.

        Args:
            symbol:     Trading symbol.
            timeframe:  Chart timeframe string.
            start_pos:  Starting index (0 = most recent).
            count:      Number of bars to retrieve.

        Returns:
            List of dicts with: time, open, high, low, close, volume.
        """
        if not _MT5_AVAILABLE or not self.is_connected():
            return []

        tf = _mt5_timeframe(timeframe)
        if tf is None:
            logger.warning("Unknown timeframe: %s", timeframe)
            return []

        try:
            rates = self._mt5.copy_rates_from_pos(symbol, tf, start_pos, count)
            if rates is None:
                return []

            return [
                {
                    "time": int(r["time"]),
                    "open": float(r["open"]),
                    "high": float(r["high"]),
                    "low": float(r["low"]),
                    "close": float(r["close"]),
                    "volume": float(r["tick_volume"]),
                }
                for r in rates
            ]
        except Exception as e:
            logger.error("copy_rates_from_pos exception: %s", e)
            return []

    # ─── Reconnection ──────────────────────────────────────────────

    def reconnect(self) -> bool:
        """
        Attempt to reconnect to MT5.
        Returns True if reconnection was successful.
        """
        logger.info("Attempting MT5 reconnection...")
        self.disconnect()
        return self.connect()


# ─── Global singleton accessor ────────────────────────────────────

def get_mt5_connector() -> MT5Connector:
    return MT5Connector()
