# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Strategy Selector (RL-based)

Selects the optimal trading strategy for current market conditions.

Phase 1: Rule-based selection using recent win rates from the database.
Phase 5: Actual reinforcement learning model (Q-learning / PPO).
"""

import logging
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Default strategy list if none are configured
_DEFAULT_STRATEGIES = [
    "smc_strategy",
    "breakout_strategy",
    "mean_reversion_strategy",
    "harmonic_fib_strategy",
    "limited_grid_strategy",
]

# Default weights (uniform)
_UNIFORM_WEIGHTS = {s: 1.0 / len(_DEFAULT_STRATEGIES) for s in _DEFAULT_STRATEGIES}


class StrategySelector:
    """
    Select the best strategy for current market conditions.

    Phase 1 (rule-based):
    - Tracks recent win rate per strategy from DB performance data.
    - Selects the strategy with the highest recent win rate.
    - Applies a minimum sample threshold (10 trades) to avoid noise.

    Phase 5 (RL):
    - Uses a Q-table or neural network to select strategies.
    - State: market regime features (volatility, trend, session).
    - Action: strategy choice.
    - Reward: PnL of trades using the selected strategy.

    Args:
        db: Optional DatabaseManager for reading performance data.
    """

    def __init__(self, db: Any = None) -> None:
        self._db = db
        self._mode: str = "rule_based"  # rule_based | rl
        self._weights: Dict[str, float] = dict(_UNIFORM_WEIGHTS)
        self._recent_performance: Dict[str, Dict[str, float]] = {}
        self._reward_history: List[Dict] = []
        self._selection_count: int = 0
        logger.info("StrategySelector initialized (mode=%s)", self._mode)

    # ─── DB Access ────────────────────────────────────────────────

    def _get_db(self) -> Any:
        """Return the database manager, raising if not set."""
        if self._db is None:
            raise RuntimeError(
                "StrategySelector: no database connection. "
                "Pass a DatabaseManager to __init__ or set_db()."
            )
        return self._db

    def set_db(self, db: Any) -> None:
        """Set or replace the database manager."""
        self._db = db
        logger.info("StrategySelector database set")

    # ─── Strategy Selection ───────────────────────────────────────

    def select_strategy(self, context: Optional[Dict] = None) -> str:
        """
        Select the best strategy for the current market context.

        Phase 1 logic:
        1. Load recent performance for all strategies from DB.
        2. Filter to strategies with >= 10 trades.
        3. Pick the one with the highest win rate.
        4. Fallback to the first configured strategy if no data.

        Args:
            context: Optional market context dict with keys like
                ``symbol``, ``volatility``, ``trend_strength``, ``session``.
                Used in Phase 5 for RL state representation.

        Returns:
            Strategy name string.
        """
        self._selection_count += 1
        context = context or {}

        if self._mode == "rl":
            return self._rl_select(context)

        return self._rule_based_select(context)

    def _rule_based_select(self, context: Dict) -> str:
        """
        Rule-based strategy selection using recent win rates.

        Returns:
            Strategy name with the highest qualifying win rate.
        """
        try:
            if self._db is not None:
                self._load_recent_performance()
        except Exception as e:
            logger.warning("Could not load performance data: %s", e)

        # Filter: minimum 10 trades
        min_trades = 10
        qualified = {
            name: perf
            for name, perf in self._recent_performance.items()
            if perf.get("total_trades", 0) >= min_trades
        }

        if qualified:
            # Pick highest win rate
            best = max(qualified.items(), key=lambda x: x[1].get("win_rate", 0.0))
            strategy_name = best[0]
            logger.debug(
                "Selected strategy '%s' (win_rate=%.1f%%, %d trades)",
                strategy_name,
                best[1].get("win_rate", 0) * 100,
                int(best[1].get("total_trades", 0)),
            )
        else:
            # Fallback: use the first default strategy
            strategy_name = _DEFAULT_STRATEGIES[0]
            logger.debug("No qualifying strategies, using default: %s", strategy_name)

        return strategy_name

    def _rl_select(self, context: Dict) -> str:
        """
        RL-based strategy selection (Phase 5 placeholder).

        Currently falls back to rule-based.
        """
        logger.debug("RL selection not yet implemented, using rule-based")
        return self._rule_based_select(context)

    # ─── Reward Update ─────────────────────────────────────────────

    def update_reward(self, strategy_name: str, reward: float) -> None:
        """
        Record a reward for a strategy selection.

        Phase 1: Stores in local history for logging.
        Phase 5: Updates Q-table or RL model parameters.

        Args:
            strategy_name: The strategy that was used.
            reward: Numeric reward (e.g., PnL in pips or normalized score).
        """
        entry = {
            "strategy": strategy_name,
            "reward": float(reward),
            "timestamp": time.time(),
        }
        self._reward_history.append(entry)

        # Keep history bounded
        if len(self._reward_history) > 10000:
            self._reward_history = self._reward_history[-5000:]

        logger.debug("Reward update: %s = %.2f", strategy_name, reward)

    # ─── Weights ────────────────────────────────────────────────────

    def get_strategy_weights(self) -> Dict[str, float]:
        """
        Get the current preference weights for all strategies.

        Phase 1: Based on recent win rates (normalized to sum to 1.0).
        Phase 5: From the RL model's policy.

        Returns:
            Dict mapping strategy name -> weight (float, sums to 1.0).
        """
        if not self._recent_performance:
            return dict(_UNIFORM_WEIGHTS)

        # Convert win rates to weights
        raw: Dict[str, float] = {}
        for name, perf in self._recent_performance.items():
            wr = perf.get("win_rate", 0.0)
            # Add a small floor to avoid zero weights
            raw[name] = max(wr, 0.1)

        # Normalize to sum to 1.0
        total = sum(raw.values())
        if total > 0:
            self._weights = {k: v / total for k, v in raw.items()}

        return dict(self._weights)

    # ─── Performance Loading ───────────────────────────────────────

    def _load_recent_performance(self) -> None:
        """
        Load recent strategy performance from the daily_performance table.

        Aggregates the last 30 days of data per strategy.
        """
        try:
            db = self._get_db()
            sql = """
                SELECT strategy,
                       COUNT(*) as total_trades,
                       SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as win_trades,
                       SUM(pnl) as total_pnl,
                       SUM(pnl_pips) as total_pnl_pips
                FROM trades
                WHERE strategy IS NOT NULL AND strategy != ''
                  AND status = 'CLOSED'
                  AND close_time >= date('now', '-30 days')
                GROUP BY strategy
            """
            rows = db.execute_query(sql)

            self._recent_performance = {}
            for row in rows:
                if hasattr(row, "keys"):
                    name = row["strategy"]
                    total = int(row["total_trades"] or 0)
                    wins = int(row["win_trades"] or 0)
                    pnl = float(row["total_pnl"] or 0)
                else:
                    name = row[0]
                    total = int(row[1] or 0)
                    wins = int(row[2] or 0)
                    pnl = float(row[4] or 0)

                self._recent_performance[name] = {
                    "total_trades": total,
                    "win_trades": wins,
                    "win_rate": wins / total if total > 0 else 0.0,
                    "total_pnl": pnl,
                }

        except Exception as e:
            logger.error("Failed to load strategy performance: %s", e)

    # ─── Info ──────────────────────────────────────────────────────

    def get_info(self) -> Dict:
        """Return selector metadata for dashboard / logging."""
        return {
            "mode": self._mode,
            "selection_count": self._selection_count,
            "n_strategies": len(self._weights),
            "reward_history_size": len(self._reward_history),
            "recent_performance": dict(self._recent_performance),
            "weights": dict(self._weights),
        }
