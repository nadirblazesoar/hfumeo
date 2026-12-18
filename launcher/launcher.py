"""
NEXUS AUTO SYSTEM - Main Launcher

Entry point for the entire trading system. This module:
  1. Parses CLI arguments
  2. Sets up Python logging (file + console)
  3. Loads configuration via ConfigManager
  4. Runs pre-flight environment checks
  5. Registers all 6 agents in priority order
  6. Starts the SystemManager main loop

استعمال (Usage):
    python -m launcher.launcher --log-level DEBUG --live
    python -m launcher.launcher --config-dir ./custom_config --no-browser
    python -m launcher.launcher --dashboard-only
"""

import argparse
import logging
import sys
import time
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import List, Optional

# پروجیکٹ روٹ کو پاتھ میں شامل کریں — add project root to sys.path
# This allows running as `python -m launcher.launcher` from the project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from core.config import ConfigManager, LogConfig, get_config, BASE_DIR, LOG_DIR
from core.system_manager import SystemManager, BaseAgent
from core.state_manager import get_state_manager
from core.event_bus import EventType, get_event_bus

from launcher.startup_manager import StartupManager
from launcher.watchdog import Watchdog

logger = logging.getLogger("launcher")


# ─── Agent registration table ────────────────────────────────────
# (import_path, class_name, agent_instance_name, priority)
# Lower priority = starts first
AGENT_REGISTRY: List[tuple] = [
    # 1. مانیٹرنگ — سب سے پہلے شروع — monitoring starts first
    ("agents.monitoring_agent",       "MonitoringAgent",       "monitoring",    0),
    # 2. مارکیٹ انٹیلیجنس — market data feeds
    ("agents.market_intelligence_agent", "MarketIntelligenceAgent", "market_intel", 10),
    # 3. حکمت عملی — strategy selection & signal generation
    ("agents.strategy_manager_agent", "StrategyManagerAgent",  "strategy",      20),
    # 4. رسک مینجمنٹ — risk checks & limits
    ("agents.risk_agent",            "RiskAgent",             "risk",          30),
    # 5. ٹریڈنگ ایجنٹ — order execution
    ("agents.trading_agent",         "TradingAgent",          "trading",       40),
    # 6. سوشل میڈیا — social sentiment (lowest priority, last to start)
    ("agents.social_media_agent",    "SocialMediaAgent",      "social_media",  50),
]


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """
    Parse command-line arguments.

    Args:
        argv: Argument list (defaults to sys.argv[1:])

    Returns:
        Parsed namespace with: config_dir, log_level, live, no_browser, dashboard_only
    """
    parser = argparse.ArgumentParser(
        prog="nexus",
        description="NEXUS AUTO SYSTEM — Automated Trading System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m launcher.launcher                    Start in demo mode
  python -m launcher.launcher --live              Enable live trading
  python -m launcher.launcher --log-level DEBUG   Verbose logging
  python -m launcher.launcher --no-browser        Disable browser automation
  python -m launcher.launcher --dashboard-only    Start dashboard without agents
  python -m launcher.launcher --config-dir ./cfg  Use custom config directory
""",
    )

    parser.add_argument(
        "--config-dir",
        type=str,
        default=None,
        help="Path to YAML config directory (default: config/)",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default=None,
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Override logging level (default: from config or INFO)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        default=False,
        help="Enable live trading (DANGEROUS — real money)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        default=False,
        help="Disable browser automation (news scraping, social)",
    )
    parser.add_argument(
        "--dashboard-only",
        action="store_true",
        default=False,
        help="Start only the dashboard backend (no trading agents)",
    )

    return parser.parse_args(argv)


def setup_logging(log_config: LogConfig, log_level_override: Optional[str] = None) -> None:
    """
    Configure Python logging with both file and console handlers.
    Uses RotatingFileHandler to keep log files bounded.

    Args:
        log_config: LogConfig dataclass from ConfigManager
        log_level_override: Optional CLI override for log level
    """
    level_str = log_level_override or log_config.level
    level = getattr(logging, level_str.upper(), logging.INFO)
    fmt = log_config.format

    # روٹ لاگر — root logger configuration
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # صاف کریں — clear existing handlers to avoid duplicates
    root_logger.handlers.clear()

    # کنسول ہینلر — console handler
    if log_config.console_output:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(logging.Formatter(fmt))
        root_logger.addHandler(console_handler)

    # فائل ہینلر — rotating file handler
    log_dir = LOG_DIR / "system"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "nexus.log"

    try:
        file_handler = RotatingFileHandler(
            filename=str(log_file),
            maxBytes=log_config.max_file_size_mb * 1024 * 1024,
            backupCount=log_config.backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(logging.Formatter(fmt))
        root_logger.addHandler(file_handler)
    except OSError as e:
        # لاگ فائل نہیں بن سکی — non-fatal, warn only
        root_logger.warning(f"Cannot create log file {log_file}: {e}")

    root_logger.info(f"Logging initialized: level={level_str}, file={log_file}")


def load_agents(system_manager: SystemManager,
                dashboard_only: bool = False) -> int:
    """
    Dynamically import and register all agents from AGENT_REGISTRY.

    Args:
        system_manager: The SystemManager instance to register agents with.
        dashboard_only: If True, skip agent registration entirely.

    Returns:
        Number of agents successfully registered.
    """
    if dashboard_only:
        logger.info("Dashboard-only mode — skipping agent registration")
        return 0

    registered = 0
    for import_path, class_name, agent_name, priority in AGENT_REGISTRY:
        try:
            module = __import__(import_path, fromlist=[class_name])
            agent_class = getattr(module, class_name)
            agent_instance = agent_class()

            # یقینی بنائیں کہ یہ BaseAgent ہے — ensure it's a BaseAgent
            if not isinstance(agent_instance, BaseAgent):
                logger.error(
                    f"{class_name} from {import_path} is not a BaseAgent subclass — skipping"
                )
                continue

            system_manager.register(agent_instance, start_priority=priority)
            registered += 1
            logger.info(f"Registered agent: {agent_name} (priority={priority})")

        except ImportError as e:
            logger.warning(f"Cannot import {class_name} from {import_path}: {e}")
        except Exception as e:
            logger.error(f"Failed to register agent {agent_name}: {e}")

    return registered


def apply_cli_overrides(args: argparse.Namespace) -> None:
    """
    Apply command-line argument overrides to the ConfigManager.

    Args:
        args: Parsed CLI arguments
    """
    config = get_config()

    if args.live:
        config.trading.live_trading = True
        config.trading.paper_trading = False
        config.mt5.demo = False
        logger.warning("LIVE TRADING ENABLED — real money at risk")

    if args.no_browser:
        config.browser.enabled = False
        logger.info("Browser automation disabled via --no-browser")


def start_dashboard() -> None:
    """
    Start the dashboard backend in a separate process/thread.
    Called when --dashboard-only is used, or alongside agents.
    """
    config = get_config()
    if not config.dashboard.enabled:
        logger.info("Dashboard disabled in config — skipping")
        return

    try:
        import uvicorn
        from dashboard.backend.main import create_dashboard_app

        app = create_dashboard_app()
        logger.info(
            f"Starting dashboard on {config.dashboard.host}:{config.dashboard.port}"
        )
        uvicorn.run(
            app,
            host=config.dashboard.host,
            port=config.dashboard.port,
            log_level="warning",
        )
    except ImportError:
        logger.warning(
            "Dashboard dependencies (fastapi/uvicorn) not installed — skipping dashboard"
        )
    except Exception as e:
        logger.error(f"Dashboard start failed: {e}")


def main(argv: Optional[List[str]] = None) -> int:
    """
    Main entry point for NEXUS AUTO SYSTEM.

    Orchestrates the full startup sequence:
      1. Parse CLI args
      2. Setup logging
      3. Load config
      4. Run preflight checks
      5. Apply CLI overrides
      6. Create SystemManager
      7. Register watchdog + agents
      8. Start & run the system

    Args:
        argv: Optional argument list (for testing)

    Returns:
        Exit code (0 = success, 1 = error)
    """
    t_start = time.time()

    # ─── 1. CLI Arguments ─────────────────────────────────────────
    args = parse_args(argv)

    # ─── 2. Load config (to get LogConfig for logging setup) ──────
    config = get_config()
    config.load(config_dir=args.config_dir)

    # ─── 3. Setup logging ─────────────────────────────────────────
    setup_logging(config.log, log_level_override=args.log_level)

    # ─── 4. Preflight checks ──────────────────────────────────────
    startup = StartupManager()
    ok, issues = startup.preflight()
    if not ok:
        logger.error("Preflight CRITICAL failures — system may not work correctly")
        for issue in issues:
            logger.error(f"  ✗ {issue}")
        # جانا جاری رکھیں لیکن تنبیہ دیں — continue but warn
        logger.warning("Continuing despite preflight issues...")

    # ─── 5. Apply CLI overrides ───────────────────────────────────
    apply_cli_overrides(args)

    # ─── 6. Dashboard-only mode ───────────────────────────────────
    if args.dashboard_only:
        logger.info("Running in dashboard-only mode")
        start_dashboard()
        return 0

    # ─── 7. Create SystemManager ──────────────────────────────────
    system_manager = SystemManager()

    # ─── 8. Register Watchdog (priority 5 — after monitoring, before others) ─
    watchdog = Watchdog(system_manager=system_manager)
    system_manager.register(watchdog, start_priority=5)
    logger.info("Watchdog registered (priority=5)")

    # ─── 9. Register all trading agents ───────────────────────────
    agent_count = load_agents(system_manager, dashboard_only=False)
    logger.info(f"Agent registration complete: {agent_count} agents registered")

    # ─── 10. Print summary ────────────────────────────────────────
    elapsed = time.time() - t_start
    logger.info(f"Startup took {elapsed:.2f}s")
    logger.info(config.summary())
    logger.info(
        f"Total registered: {agent_count} agents + 1 watchdog = "
        f"{agent_count + 1} components"
    )

    # ─── 11. Start & Run ──────────────────────────────────────────
    try:
        system_manager.start_all()
        system_manager.run()  # blocks until shutdown
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt — shutting down")
    except Exception as e:
        logger.critical(f"Fatal error in main loop: {e}\n{traceback.format_exc()}")
        try:
            system_manager.stop_all()
        except Exception:
            pass
        return 1

    logger.info("NEXUS AUTO SYSTEM exited cleanly")
    return 0


# ─── Script entry point ──────────────────────────────────────────
if __name__ == "__main__":
    sys.exit(main())
