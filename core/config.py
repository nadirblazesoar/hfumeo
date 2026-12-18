# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Core Configuration Manager
YAML-based configuration with environment override support.
"""

import os
import yaml
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Union
from dataclasses import dataclass, field
from copy import deepcopy

logger = logging.getLogger(__name__)


# ─── Base Directory ───────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
LOG_DIR = BASE_DIR / "logs"
DATABASE_DIR = BASE_DIR / "database"


@dataclass
class MT5Config:
    """MetaTrader 5 connection settings."""
    login: int = 0
    password: str = ""
    server: str = ""
    path: str = ""
    timeout: int = 30000          # connection timeout in ms
    ping_timeout: int = 5000
    demo: bool = True             # Phase 1: default demo
    enabled: bool = True


@dataclass
class RiskConfig:
    """Risk management parameters."""
    max_risk_per_trade_pct: float = 1.0
    max_daily_loss_pct: float = 3.0
    max_drawdown_pct: float = 10.0
    max_open_positions: int = 5
    max_correlated_positions: int = 2
    correlation_threshold: float = 0.7
    min_risk_reward: float = 1.5
    default_sl_atr_multiplier: float = 1.5
    default_tp_atr_multiplier: float = 3.0


@dataclass
class TradingConfig:
    """Trading session and execution settings."""
    live_trading: bool = False    # Phase 1: default OFF
    paper_trading: bool = True
    max_slippage_pips: float = 3.0
    retry_attempts: int = 3
    retry_delay_sec: float = 1.0
    magic_number: int = 777001
    comment_prefix: str = "NEXUS"


@dataclass
class StrategyConfig:
    """Strategy-level configuration."""
    default_timeframe: str = "H1"
    entry_timeframe: str = "M15"
    bias_timeframe: str = "H4"
    enabled_strategies: list = field(default_factory=lambda: [])
    symbols: list = field(default_factory=lambda: ["EURUSD", "GBPUSD", "XAUUSD"])


@dataclass
class BrowserConfig:
    """Browser automation settings."""
    chrome_profile_path: str = ""
    headless: bool = True
    page_load_timeout: int = 30
    browser_timeout: int = 60
    enabled: bool = True


@dataclass
class DashboardConfig:
    """Dashboard backend settings."""
    host: str = "127.0.0.1"
    port: int = 8900
    enabled: bool = True
    ws_heartbeat_interval: int = 30


@dataclass
class LogConfig:
    """Logging configuration."""
    level: str = "INFO"
    format: str = "%(asctime)s | %(name)-25s | %(levelname)-8s | %(message)s"
    max_file_size_mb: int = 50
    backup_count: int = 5
    console_output: bool = True


@dataclass
class AIConfig:
    """AI / ML module settings."""
    mode: str = "research"     # research | meta_label | live_rl
    feature_cache_size: int = 10000
    model_save_dir: str = str(BASE_DIR / "ai" / "models")
    backtest_window_days: int = 365


class ConfigManager:
    """
    Central configuration manager for NEXUS AUTO SYSTEM.
    
    Loads settings from YAML files, supports environment variable
    overrides, and provides typed access to all subsystems.
    
    Usage:
        config = ConfigManager()
        config.load()
        print(config.risk.max_drawdown_pct)
    """

    _instance: Optional["ConfigManager"] = None

    def __new__(cls) -> "ConfigManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self._raw: Dict[str, Any] = {}
        self.mt5 = MT5Config()
        self.risk = RiskConfig()
        self.trading = TradingConfig()
        self.strategy = StrategyConfig()
        self.browser = BrowserConfig()
        self.dashboard = DashboardConfig()
        self.log = LogConfig()
        self.ai = AIConfig()

    # ─── Loaders ──────────────────────────────────────────────────

    def load(self, config_dir: Optional[Union[str, Path]] = None) -> None:
        """Load all YAML config files from the given directory."""
        directory = Path(config_dir) if config_dir else CONFIG_DIR
        if not directory.exists():
            logger.warning(f"Config directory not found: {directory}, using defaults")
            self._apply_env_overrides()
            return

        # Load each YAML file if it exists
        for name in ["system", "strategies", "risk"]:
            filepath = directory / f"{name}.yaml"
            if filepath.exists():
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f) or {}
                    self._raw[name] = data
                    logger.info(f"Loaded config: {filepath}")
                except Exception as e:
                    logger.error(f"Failed to load {filepath}: {e}")

        self._apply_yaml_overrides()
        self._apply_env_overrides()
        self._ensure_directories()
        logger.info("Configuration loaded successfully")

    def _apply_yaml_overrides(self) -> None:
        """Apply values from loaded YAML files to dataclass instances."""
        system = self._raw.get("system", {})
        risk_yaml = self._raw.get("risk", {})
        strategy_yaml = self._raw.get("strategies", {})

        # System section
        self._apply_section(system, {
            "mt5": self.mt5,
            "trading": self.trading,
            "browser": self.browser,
            "dashboard": self.dashboard,
            "log": self.log,
            "ai": self.ai,
        })

        # Risk section (direct or nested)
        risk_data = risk_yaml.get("risk", risk_yaml)
        self._apply_dataclass(risk_data, self.risk)

        # Strategy section
        strat_data = strategy_yaml.get("strategies", strategy_yaml)
        self._apply_dataclass(strat_data, self.strategy)

    def _apply_section(self, data: dict, mapping: dict) -> None:
        """Apply nested YAML section to corresponding dataclass."""
        for key, dataclass_obj in mapping.items():
            if key in data and isinstance(data[key], dict):
                self._apply_dataclass(data[key], dataclass_obj)

    def _apply_dataclass(self, data: dict, obj: Any) -> None:
        """Apply dict values to a dataclass instance."""
        for key, value in data.items():
            if hasattr(obj, key):
                current = getattr(obj, key)
                if isinstance(current, bool):
                    value = bool(value)
                elif isinstance(current, int):
                    value = int(value)
                elif isinstance(current, float):
                    value = float(value)
                setattr(obj, key, value)

    def _apply_env_overrides(self) -> None:
        """Apply environment variable overrides (NEXUS_ prefix)."""
        env_map = {
            "NEXUS_MT5_LOGIN": ("mt5", "login", int),
            "NEXUS_MT5_PASSWORD": ("mt5", "password", str),
            "NEXUS_MT5_SERVER": ("mt5", "server", str),
            "NEXUS_MT5_PATH": ("mt5", "path", str),
            "NEXUS_LIVE_TRADING": ("trading", "live_trading", lambda v: v.lower() in ("1", "true", "yes")),
            "NEXUS_DEMO": ("mt5", "demo", lambda v: v.lower() in ("1", "true", "yes")),
            "NEXUS_LOG_LEVEL": ("log", "level", str),
            "NEXUS_DASHBOARD_PORT": ("dashboard", "port", int),
        }
        for env_var, (section, attr, cast) in env_map.items():
            val = os.environ.get(env_var)
            if val is not None:
                try:
                    setattr(getattr(self, section), attr, cast(val))
                    logger.info(f"Env override: {env_var} -> {section}.{attr}")
                except Exception as e:
                    logger.warning(f"Failed to apply env {env_var}: {e}")

    def _ensure_directories(self) -> None:
        """Ensure all required directories exist."""
        for d in [LOG_DIR, LOG_DIR / "system", LOG_DIR / "trading",
                   LOG_DIR / "agents", LOG_DIR / "browser", DATABASE_DIR]:
            d.mkdir(parents=True, exist_ok=True)

    # ─── Accessors ────────────────────────────────────────────────

    def get_raw(self, section: str = "") -> Dict[str, Any]:
        """Get raw YAML data, optionally filtered by section."""
        if section:
            return deepcopy(self._raw.get(section, {}))
        return deepcopy(self._raw)

    def to_dict(self) -> Dict[str, Any]:
        """Export all config as a plain dict for serialization."""
        import dataclasses
        result = {}
        for attr_name in ["mt5", "risk", "trading", "strategy",
                          "browser", "dashboard", "log", "ai"]:
            obj = getattr(self, attr_name)
            if dataclasses.is_dataclass(obj):
                result[attr_name] = dataclasses.asdict(obj)
        return result

    def summary(self) -> str:
        """Human-readable config summary for logging."""
        return (
            f"NEXUS Config Summary:\n"
            f"  MT5: server={self.mt5.server}, demo={self.mt5.demo}\n"
            f"  Trading: live={self.trading.live_trading}, paper={self.trading.paper_trading}\n"
            f"  Risk: max_risk={self.risk.max_risk_per_trade_pct}%, "
            f"max_dd={self.risk.max_drawdown_pct}%\n"
            f"  Symbols: {self.strategy.symbols}\n"
            f"  Dashboard: {self.dashboard.host}:{self.dashboard.port}\n"
            f"  AI mode: {self.ai.mode}"
        )


# ─── Global singleton accessor ────────────────────────────────────
def get_config() -> ConfigManager:
    return ConfigManager()
