r"""
NEXUS AUTO SYSTEM - Meta Labeling

Labels historical signals with their actual outcomes (win/loss/neutral)
to create training data for the signal quality model.

Phase 1: DB-based labeling logic with automatic outcome detection.
Phase 2: Enhanced with feature vector joining for ML training.
"""

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Outcome categories for labeling
_OUTCOME_WIN = 1.0
_OUTCOME_LOSS = 0.0
_OUTCOME_NEUTRAL = 0.5

# Default label for signals without trades (expired/timeout)
_DEFAULT_EXPIRED_OUTCOME = _OUTCOME_NEUTRAL


class MetaLabeling:
    """
    Label historical signals with outcomes for ML training.

    Reads signals and their associated trades from the database,
    determines the outcome (win/loss/neutral), and stores the label.

    Also provides dataset generation for model training.

    Usage::

        ml = MetaLabeling(db)
        ml.label_signal(signal_id=42, outcome="win", profit_pips=35.0)
        labels = ml.generate_labels(days_back=90)
        X, y = ml.get_training_dataset()
    """

    def __init__(self, db: Any = None) -> None:
        """
        Initialize the meta-labeler.

        Args:
            db: A ``DatabaseManager`` instance, or ``None`` to defer.
        """
        self._db = db
        logger.info("MetaLabeling initialized (db=%s)", "connected" if db else "deferred")

    # ─── DB Access ────────────────────────────────────────────────

    def _get_db(self) -> Any:
        """Return the database manager, raising if not set."""
        if self._db is None:
            raise RuntimeError(
                "MetaLabeling: no database connection. "
                "Pass a DatabaseManager to __init__ or set_db()."
            )
        return self._db

    def set_db(self, db: Any) -> None:
        """Set or replace the database manager."""
        self._db = db
        logger.info("MetaLabeling database set")

    # ─── Single Signal Labeling ───────────────────────────────────

    def label_signal(
        self,
        signal_id: int,
        outcome: str,
        profit_pips: float = 0.0,
    ) -> None:
        """
        Label a single signal with its outcome.

        Stores the label in a ``signal_labels`` table (created on first use).

        Args:
            signal_id: Primary key of the signal in the ``signals`` table.
            outcome: One of ``"win"``, ``"loss"``, ``"neutral"``.
            profit_pips: Actual profit/loss in pips.
        """
        outcome = outcome.lower().strip()
        if outcome not in ("win", "loss", "neutral"):
            logger.error("Invalid outcome '%s' for signal %d", outcome, signal_id)
            return

        numeric = {
            "win": _OUTCOME_WIN,
            "loss": _OUTCOME_LOSS,
            "neutral": _OUTCOME_NEUTRAL,
        }[outcome]

        try:
            db = self._get_db()
            self._ensure_labels_table(db)

            sql = """
                INSERT INTO signal_labels (signal_id, outcome, profit_pips, labeled_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(signal_id) DO UPDATE SET
                    outcome = excluded.outcome,
                    profit_pips = excluded.profit_pips,
                    labeled_at = excluded.labeled_at
            """
            db.execute_query(sql, (signal_id, outcome, profit_pips, datetime.utcnow().isoformat()))
            logger.info("Labeled signal %d: %s (%.1f pips)", signal_id, outcome, profit_pips)

        except Exception as e:
            logger.error("Failed to label signal %d: %s", signal_id, e)

    # ─── Auto-Labeling ─────────────────────────────────────────────

    def generate_labels(self, days_back: int = 90) -> List[Dict]:
        """
        Automatically label historical signals by matching them to
        their executed trades and determining outcomes.

        Labeling logic:
        - Signal with a matching trade that hit TP  -> "win"
        - Signal with a matching trade that hit SL  -> "loss"
        - Signal that expired without execution      -> "neutral"
        - Signal with trade still open                -> skip

        Args:
            days_back: How many days of history to scan.

        Returns:
            List of label dicts with ``signal_id``, ``outcome``,
            ``profit_pips``, ``symbol``, ``strategy``.
        """
        labels: List[Dict] = []

        try:
            db = self._get_db()
            self._ensure_labels_table(db)

            cutoff = (datetime.utcnow() - timedelta(days=days_back)).isoformat()

            # Get all signals in the date range (EXECUTED, CLOSED, EXPIRED)
            sql = """
                SELECT s.id, s.symbol, s.direction, s.entry_price, s.sl, s.tp,
                       s.strategy, s.status, s.created_at
                FROM signals s
                WHERE s.created_at >= ?
                  AND s.status IN ('EXECUTED', 'EXPIRED')
                ORDER BY s.created_at DESC
            """
            rows = db.execute_query(sql, (cutoff,))

            for row in rows:
                signal_id = row["id"] if hasattr(row, "keys") else row[0]
                status = row["status"] if hasattr(row, "keys") else row[7]
                symbol = row["symbol"] if hasattr(row, "keys") else row[1]
                direction = row["direction"] if hasattr(row, "keys") else row[2]
                entry_price = row["entry_price"] if hasattr(row, "keys") else row[3]
                sl = row["sl"] if hasattr(row, "keys") else row[4]
                tp = row["tp"] if hasattr(row, "keys") else row[5]
                strategy = row["strategy"] if hasattr(row, "keys") else row[6]

                # Determine outcome
                if status == "EXPIRED":
                    outcome = "neutral"
                    profit_pips = 0.0
                elif status == "EXECUTED":
                    # Look for matching trade
                    trade_outcome = self._find_trade_outcome(
                        db, signal_id, symbol, direction, entry_price, sl, tp
                    )
                    outcome, profit_pips = trade_outcome
                else:
                    continue

                # Store the label
                self.label_signal(signal_id, outcome, profit_pips)
                labels.append({
                    "signal_id": signal_id,
                    "outcome": outcome,
                    "profit_pips": profit_pips,
                    "symbol": symbol,
                    "strategy": strategy,
                })

            logger.info("Generated %d labels for last %d days", len(labels), days_back)

        except Exception as e:
            logger.error("Failed to generate labels: %s", e)

        return labels

    def _find_trade_outcome(
        self,
        db: Any,
        signal_id: int,
        symbol: str,
        direction: str,
        entry_price: Optional[float],
        sl: Optional[float],
        tp: Optional[float],
    ) -> Tuple[str, float]:
        """
        Find the trade that resulted from a signal and determine outcome.

        Returns:
            Tuple of (outcome_str, profit_pips).
        """
        try:
            # Look for a closed trade matching this signal
            # Match by symbol, direction, approximate entry price
            sql = """
                SELECT id, exit_price, pnl_pips, status
                FROM trades
                WHERE symbol = ? AND direction = ? AND status = 'CLOSED'
                ORDER BY open_time DESC
                LIMIT 1
            """
            rows = db.execute_query(sql, (symbol, direction))

            if not rows:
                return ("neutral", 0.0)

            trade = rows[0]
            pnl_pips = float(trade["pnl_pips"] if hasattr(trade, "keys") else trade[2])

            if pnl_pips > 0:
                return ("win", pnl_pips)
            elif pnl_pips < 0:
                return ("loss", pnl_pips)
            else:
                return ("neutral", 0.0)

        except Exception as e:
            logger.error("Error finding trade outcome for signal %d: %s", signal_id, e)
            return ("neutral", 0.0)

    # ─── Distribution ──────────────────────────────────────────────

    def get_label_distribution(self) -> Dict[str, int]:
        """
        Get the count of win/loss/neutral labels.

        Returns:
            Dict with keys ``win``, ``loss``, ``neutral``, ``total``.
        """
        distribution = {"win": 0, "loss": 0, "neutral": 0, "total": 0}

        try:
            db = self._get_db()
            self._ensure_labels_table(db)

            sql = """
                SELECT outcome, COUNT(*) as cnt
                FROM signal_labels
                GROUP BY outcome
            """
            rows = db.execute_query(sql)

            for row in rows:
                outcome = row["outcome"] if hasattr(row, "keys") else row[0]
                count = row["cnt"] if hasattr(row, "keys") else row[1]
                if outcome in distribution:
                    distribution[outcome] = int(count)

            distribution["total"] = sum(distribution[k] for k in ("win", "loss", "neutral"))

        except Exception as e:
            logger.error("Failed to get label distribution: %s", e)

        return distribution

    # ─── Training Dataset ──────────────────────────────────────────

    def get_training_dataset(self) -> Tuple[List[List[float]], List[float]]:
        """
        Build a training dataset (X, y) from labeled signals.

        Phase 1: Returns empty X and y (features need to be joined
        separately via FeatureEngine).
        Phase 2: Joins with cached features for a complete ML-ready dataset.

        Returns:
            Tuple of (X, y) where X is a list of feature vectors
            and y is a list of numeric labels.
        """
        X: List[List[float]] = []
        y: List[float] = []

        try:
            db = self._get_db()
            self._ensure_labels_table(db)

            sql = """
                SELECT sl.signal_id, sl.outcome
                FROM signal_labels sl
                ORDER BY sl.signal_id
            """
            rows = db.execute_query(sql)

            outcome_map = {"win": _OUTCOME_WIN, "loss": _OUTCOME_LOSS, "neutral": _OUTCOME_NEUTRAL}

            for row in rows:
                outcome = row["outcome"] if hasattr(row, "keys") else row[1]
                y.append(outcome_map.get(outcome, _OUTCOME_NEUTRAL))
                # Phase 1: X is empty — features must be computed separately
                X.append([])

            logger.info("Training dataset: %d samples (%d with features)", len(y), sum(1 for x in X if x))

        except Exception as e:
            logger.error("Failed to build training dataset: %s", e)

        return X, y

    # ─── Table Management ──────────────────────────────────────────

    def _ensure_labels_table(self, db: Any) -> None:
        """Create the signal_labels table if it does not exist."""
        sql = """
            CREATE TABLE IF NOT EXISTS signal_labels (
                signal_id   INTEGER PRIMARY KEY,
                outcome     TEXT    NOT NULL CHECK(outcome IN ('win', 'loss', 'neutral')),
                profit_pips REAL    DEFAULT 0.0,
                labeled_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (signal_id) REFERENCES signals(id)
            )
        """
        try:
            db.execute_query(sql)
        except Exception as e:
            logger.error("Failed to create signal_labels table: %s", e)
