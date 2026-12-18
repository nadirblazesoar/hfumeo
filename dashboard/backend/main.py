# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Dashboard Backend

REST API only. Real-time events go through Redis -> Node.js gateway -> WebSocket.

Gracefully handles the case where FastAPI / uvicorn are not installed:
logs a warning and provides a no-op fallback so the rest of the
system is unaffected.
"""

import logging
from copy import deepcopy
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# ─── Try importing FastAPI ────────────────────────────────────
_FASTAPI_AVAILABLE = False
try:
    from fastapi import FastAPI, Query
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse
    _FASTAPI_AVAILABLE = True
except ImportError:
    logger.warning(
        "FastAPI not installed — dashboard backend is disabled. "
        "Install with: pip install fastapi uvicorn websockets"
    )

# ─── Try importing uvicorn ────────────────────────────────────
_UVICORN_AVAILABLE = False
try:
    import uvicorn
    _UVICORN_AVAILABLE = True
except ImportError:
    pass


# ══════════════════════════════════════════════════════════════
#  APPLICATION FACTORY
# ══════════════════════════════════════════════════════════════

if not _FASTAPI_AVAILABLE:

    class _NoopApp:
        """Fallback when FastAPI is not installed."""

        def __init__(self, *a, **kw):
            pass

        def on_event(self, event):
            def decorator(func):
                return func
            return decorator

        def get(self, path, **kw):
            def decorator(func):
                return func
            return decorator

        def post(self, path, **kw):
            def decorator(func):
                return func
            return decorator

        def websocket(self, path, **kw):
            def decorator(func):
                return func
            return decorator

        def add_middleware(self, cls, **kw):
            pass

    app = _NoopApp()

    def create_dashboard_app():
        logger.warning("create_dashboard_app() called but FastAPI is not available")
        return app

    def run_dashboard():
        logger.warning(
            "Cannot run dashboard: FastAPI/uvicorn not installed. "
            "Install with: pip install fastapi uvicorn websockets"
        )

else:
    # ─── Real FastAPI App ─────────────────────────────────────

    app = FastAPI(
        title="NEXUS AUTO SYSTEM",
        description="Real-time trading dashboard API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS — allow localhost origins for development
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://localhost:5173",
            "http://localhost:8900",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:8900",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ─── Helper: Safe service access ───────────────────────────

    def _safe_call(func, *args, default=None, **kwargs):
        """Call a service function and return default on any exception."""
        try:
            return func(*args, **kwargs)
        except Exception as e:
            logger.debug("Service call error (%s): %s", getattr(func, '__qualname__', '?'), e)
            return default if default is not None else {"error": str(e)}

    def _get_state_snapshot() -> Dict[str, Any]:
        """Get system state snapshot safely."""
        try:
            from core.state_manager import get_state_manager
            return get_state_manager().get_snapshot()
        except Exception as e:
            logger.error("Failed to get state snapshot: %s", e)
            return {"error": "state_manager unavailable", "phase": "unknown"}

    def _get_full_status() -> Dict[str, Any]:
        """Get full system status including event bus stats."""
        try:
            from core.event_bus import get_event_bus
            from core.state_manager import get_state_manager

            state = get_state_manager().get_snapshot()
            bus_stats = get_event_bus().get_stats()

            return {
                **state,
                "event_bus_stats": bus_stats,
            }
        except Exception as e:
            logger.error("Failed to get full status: %s", e)
            return {"error": str(e)}

    def _mask_config(config_dict: Dict) -> Dict:
        """Mask sensitive fields in config before sending to client."""
        masked = deepcopy(config_dict)
        if "mt5" in masked:
            masked["mt5"]["password"] = "******"
        return masked

    # ─── Startup / Shutdown Events ─────────────────────────────

    @app.on_event("startup")
    async def on_startup():
        """Connect database and Redis bridge on startup."""
        try:
            from database.repositories import DatabaseManager
            db = DatabaseManager()
            db.initialize()
            logger.info("Dashboard: database connected")
        except Exception as e:
            logger.error("Dashboard startup DB error: %s", e)

        # Initialize Redis bridge for real-time event forwarding
        try:
            from core.redis_bridge import get_redis_bridge
            redis_bridge = get_redis_bridge()
            redis_bridge.initialize()
            logger.info("Dashboard: Redis bridge initialized")
        except Exception as e:
            logger.error("Dashboard startup Redis bridge error: %s", e)

        logger.info("Dashboard backend started")

    @app.on_event("shutdown")
    async def on_shutdown():
        """Disconnect database and Redis bridge on shutdown."""
        try:
            from core.redis_bridge import get_redis_bridge
            redis_bridge = get_redis_bridge()
            redis_bridge.shutdown()
            logger.info("Dashboard: Redis bridge shut down")
        except Exception as e:
            logger.error("Dashboard shutdown Redis bridge error: %s", e)

        try:
            from database.repositories import DatabaseManager
            db = DatabaseManager()
            db.close()
            logger.info("Dashboard: database closed")
        except Exception as e:
            logger.error("Dashboard shutdown DB error: %s", e)

    # ══════════════════════════════════════════════════════════
    #  REST API ENDPOINTS
    # ══════════════════════════════════════════════════════════

    @app.get("/api/status")
    async def api_status():
        """
        System status from state_manager snapshot.
        Includes phase, uptime, connections, agent states, and risk status.
        """
        return _get_full_status()

    @app.get("/api/portfolio")
    async def api_portfolio():
        """
        Portfolio summary: balance, equity, margin, drawdown, daily P&L.
        """
        try:
            from trading.engine.portfolio_manager import get_portfolio_manager
            pm = get_portfolio_manager()
            return pm.get_portfolio_summary()
        except Exception as e:
            logger.error("Portfolio endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/positions")
    async def api_positions():
        """
        Open positions from PositionManager.
        Returns list of active position dicts with P&L.
        """
        try:
            from trading.engine.position_manager import get_position_manager
            pm = get_position_manager()
            positions = pm.get_all_positions()
            # Convert int keys to strings for JSON serialization
            return {
                "positions": {str(k): v for k, v in positions.items()},
                "count": len(positions),
                "summary": pm.get_summary(),
            }
        except Exception as e:
            logger.error("Positions endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/signals")
    async def api_signals():
        """
        Active signals from state_manager.
        Returns currently pending (unexecuted) signals.
        """
        try:
            from core.state_manager import get_state_manager
            sm = get_state_manager()
            signals = sm.pending_signals
            return {
                "signals": signals,
                "count": len(signals),
            }
        except Exception as e:
            logger.error("Signals endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/risk")
    async def api_risk():
        """
        Risk summary from RiskEngine.
        Includes pause state, guard statuses, and configured limits.
        """
        try:
            from trading.risk.risk_engine import get_risk_engine
            engine = get_risk_engine()
            return engine.get_risk_summary()
        except Exception as e:
            logger.error("Risk endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/performance")
    async def api_performance(days: int = Query(default=30, ge=1, le=365)):
        """
        Performance report for the specified period.

        Query params:
            days: Number of days to look back (default: 30, max: 365)
        """
        try:
            from trading.performance.performance_tracker import get_performance_tracker
            tracker = get_performance_tracker()
            return tracker.get_performance_report(period_days=days)
        except Exception as e:
            logger.error("Performance endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/agents")
    async def api_agents():
        """
        Agent states from state_manager.
        Returns all registered agents and their current lifecycle state.
        """
        try:
            from core.state_manager import get_state_manager
            sm = get_state_manager()
            return {
                "agents": sm.get_all_agent_states(),
                "connections": sm.get_all_connections(),
            }
        except Exception as e:
            logger.error("Agents endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/event-stats")
    async def api_event_stats():
        """
        Event bus statistics.
        Returns published/delivered/error counts and subscription info.
        """
        try:
            from core.event_bus import get_event_bus
            bus = get_event_bus()
            return {
                "stats": bus.get_stats(),
            }
        except Exception as e:
            logger.error("Event stats endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    # ─── Trading Control Endpoints ─────────────────────────────

    @app.post("/api/trading/pause")
    async def api_trading_pause():
        """
        Pause trading (risk emergency).
        Immediately rejects all new signals until resumed.
        """
        try:
            from trading.risk.risk_engine import get_risk_engine
            engine = get_risk_engine()
            engine.pause_risk(reason="Dashboard manual pause")
            return {"status": "paused", "message": "Trading paused via dashboard"}
        except Exception as e:
            logger.error("Pause endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.post("/api/trading/resume")
    async def api_trading_resume():
        """
        Resume trading after a pause.
        Note: does NOT reset drawdown or daily loss guards.
        """
        try:
            from trading.risk.risk_engine import get_risk_engine
            engine = get_risk_engine()
            engine.resume_risk()
            return {"status": "resumed", "message": "Trading resumed via dashboard"}
        except Exception as e:
            logger.error("Resume endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.post("/api/trading/close-all")
    async def api_trading_close_all():
        """
        Close all open positions.
        Sends a close request for every open position via MT5.
        """
        try:
            from trading.engine.position_manager import get_position_manager
            from trading.broker.mt5_connector import get_mt5_connector

            pm = get_position_manager()
            mt5 = get_mt5_connector()

            positions = pm.get_all_positions()
            if not positions:
                return {"status": "no_positions", "closed": 0}

            closed = 0
            failed = 0
            errors = []

            for ticket, pos in positions.items():
                try:
                    symbol = pos.get("symbol", "")
                    direction = pos.get("direction", "")
                    volume = pos.get("volume", 0.0)

                    # Determine close direction
                    close_type = mt5.ORDER_TYPE_SELL if direction == "BUY" else mt5.ORDER_TYPE_BUY

                    result = mt5.close_position(ticket)
                    if result:
                        closed += 1
                    else:
                        failed += 1
                        errors.append(f"ticket={ticket}: close failed")
                except Exception as ex:
                    failed += 1
                    errors.append(f"ticket={ticket}: {ex}")

            # Sync positions after close attempts
            pm.sync_positions()

            return {
                "status": "completed",
                "closed": closed,
                "failed": failed,
                "errors": errors if errors else None,
            }

        except Exception as e:
            logger.error("Close-all endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    # ─── Configuration Endpoint ────────────────────────────────

    @app.get("/api/config")
    async def api_config():
        """
        Current configuration (passwords masked).
        Returns the full config dict with sensitive fields hidden.
        """
        try:
            from core.config import get_config
            config = get_config()
            return _mask_config(config.to_dict())
        except Exception as e:
            logger.error("Config endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    @app.get("/api/redis/status")
    async def api_redis_status():
        """
        Redis bridge status.
        Returns whether the bridge is connected, the channel name, and publish stats.
        """
        try:
            from core.redis_bridge import get_redis_bridge
            bridge = get_redis_bridge()
            return bridge.get_stats()
        except Exception as e:
            logger.error("Redis status endpoint error: %s", e)
            return JSONResponse(
                status_code=500,
                content={"error": str(e)},
            )

    # ─── App factory ────────────────────────────────────────────

    def create_dashboard_app():
        """Return the configured FastAPI application instance."""
        return app

    def run_dashboard(host: Optional[str] = None, port: Optional[int] = None):
        """
        Run the dashboard server with uvicorn.

        Args:
            host: Override host from config (default: 127.0.0.1)
            port: Override port from config (default: 8900)
        """
        if not _UVICORN_AVAILABLE:
            logger.error(
                "Cannot run dashboard: uvicorn not installed. "
                "Install with: pip install uvicorn"
            )
            return

        # Load config for host/port
        try:
            from core.config import get_config
            cfg = get_config()
            _host = host or cfg.dashboard.host
            _port = port or cfg.dashboard.port
        except Exception:
            _host = host or "127.0.0.1"
            _port = port or 8900

        logger.info(
            "Starting NEXUS dashboard at http://%s:%d", _host, _port
        )
        uvicorn.run(app, host=_host, port=_port, log_level="info")
