# free signals: https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Signal Quality Model

Scores trade signal quality on a 0-1 scale.

Phase 1: Heuristic-based scoring using confidence, risk-reward ratio,
         confluence count, RSI zone, and ADX trend strength.
Phase 2: Actual sklearn/xgboost model trained on meta-labeled data.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import get_config

logger = logging.getLogger(__name__)


class SignalModel:
    """
    ML model for signal quality scoring.

    Phase 1 uses a heuristic function that combines:
    - Strategy confidence (0-1)
    - Risk-reward ratio (higher is better, capped at 5.0)
    - Confluence count (number of confirming factors)
    - RSI zone bonus (oversold/overbought entries)
    - ADX trend strength bonus

    Phase 2 will replace the heuristic with a trained model.

    Usage::

        model = SignalModel()
        score = model.predict_signal_quality(features)
    """

    def __init__(self, mode: Optional[str] = None) -> None:
        config = get_config()
        self._mode = mode or config.ai.mode  # research | meta_label | live_rl
        self._model: Any = None
        self._model_version: str = "heuristic-v1"
        self._trained_at: Optional[float] = None
        self._training_samples: int = 0
        self._feature_names: List[str] = []
        logger.info("SignalModel initialized (mode=%s)", self._mode)

    # ─── Prediction ───────────────────────────────────────────────

    def predict_signal_quality(self, features: Dict[str, float]) -> float:
        """
        Predict the quality of a trade signal.

        Args:
            features: Feature dict from ``FeatureEngine.compute_features``.
                      Also supports signal-level keys: ``confidence``,
                      ``risk_reward``, ``confluence_count``.

        Returns:
            Quality score between 0.0 and 1.0.
        """
        if self._mode == "live_rl" and self._model is not None:
            return self._predict_with_model(features)

        return self._heuristic_score(features)

    def _heuristic_score(self, features: Dict[str, float]) -> float:
        """
        Compute a heuristic quality score from features.

        Scoring components (all normalized to 0-1):
        1. Confidence weight (40%): strategy's own confidence estimate
        2. Risk-reward weight (25%): higher R:R = higher score
        3. Confluence weight (20%): number of aligning factors
        4. RSI zone bonus (8%): entry in extreme zone
        5. ADX trend bonus (7%): stronger trend = higher score
        """
        score = 0.0

        # 1. Confidence (0-1)
        confidence = float(features.get("confidence", 0.5))
        confidence = max(0.0, min(1.0, confidence))
        score += confidence * 0.40

        # 2. Risk-reward ratio (capped at 5.0, mapped to 0-1)
        rr = float(features.get("risk_reward", 1.5))
        rr = max(0.0, min(5.0, rr))
        score += (rr / 5.0) * 0.25

        # 3. Confluence count (0-5 mapped to 0-1)
        confluence = float(features.get("confluence_count", 1))
        confluence = max(0.0, min(5.0, confluence))
        score += (confluence / 5.0) * 0.20

        # 4. RSI zone bonus
        rsi = float(features.get("rsi_14", 50.0))
        rsi_bonus = 0.0
        if 25 <= rsi <= 35:  # Oversold zone — good for BUY
            rsi_bonus = 1.0 - abs(rsi - 30.0) / 10.0
        elif 65 <= rsi <= 75:  # Overbought zone — good for SELL
            rsi_bonus = 1.0 - abs(rsi - 70.0) / 10.0
        score += rsi_bonus * 0.08

        # 5. ADX trend strength bonus (above 25 = trending)
        adx = float(features.get("adx_14", 0.0))
        adx_bonus = 0.0
        if adx > 25:
            adx_bonus = min(1.0, (adx - 25.0) / 25.0)
        score += adx_bonus * 0.07

        # Clamp to [0, 1]
        score = max(0.0, min(1.0, score))
        return score

    def _predict_with_model(self, features: Dict[str, float]) -> float:
        """
        Predict using a trained ML model (Phase 2).

        Falls back to heuristic if the model is not available or
        prediction fails.
        """
        try:
            if self._model is None:
                logger.warning("No trained model, falling back to heuristic")
                return self._heuristic_score(features)

            # Phase 2: convert features dict to vector and call model.predict_proba
            # vector = [features.get(name, 0.0) for name in self._feature_names]
            # proba = self._model.predict_proba([vector])[0]
            # return float(proba[1])  # probability of good signal

            logger.debug("Phase 2 model prediction not yet implemented")
            return self._heuristic_score(features)

        except Exception as e:
            logger.error("Model prediction failed, falling back to heuristic: %s", e)
            return self._heuristic_score(features)

    # ─── Training (Phase 2) ────────────────────────────────────────

    def train(self, X: List[List[float]], y: List[float]) -> Dict:
        """
        Train the signal quality model.

        Phase 1: Logs the call and returns placeholder metrics.
        Phase 2: Trains an sklearn/xgboost classifier or regressor.

        Args:
            X: Feature matrix (list of feature vectors).
            y: Target labels (0.0 = bad signal, 1.0 = good signal).

        Returns:
            Dict with training metrics.
        """
        logger.info("train() called with %d samples (mode=%s)", len(X), self._mode)

        if self._mode != "live_rl":
            logger.info("Mode is '%s' — training is a no-op in Phase 1", self._mode)
            return {
                "status": "skipped",
                "reason": f"mode={self._mode}, training only in live_rl mode",
                "samples": len(X),
            }

        # Phase 2 placeholder
        self._trained_at = time.time()
        self._training_samples = len(X)

        return {
            "status": "placeholder",
            "mode": self._mode,
            "samples": len(X),
            "model_version": self._model_version,
            "trained_at": self._trained_at,
        }

    # ─── Save / Load ───────────────────────────────────────────────

    def save_model(self, path: Optional[str] = None) -> bool:
        """
        Save model metadata and weights to disk.

        Args:
            path: Directory or file path. Defaults to config's model_save_dir.

        Returns:
            ``True`` if saved successfully.
        """
        if path is None:
            path = get_config().ai.model_save_dir

        try:
            save_dir = Path(path)
            save_dir.mkdir(parents=True, exist_ok=True)

            # Save metadata
            metadata = {
                "model_version": self._model_version,
                "mode": self._mode,
                "trained_at": self._trained_at,
                "training_samples": self._training_samples,
                "feature_names": self._feature_names,
                "has_model_weights": self._model is not None,
            }
            meta_path = save_dir / "signal_model_meta.json"
            with open(meta_path, "w") as f:
                json.dump(metadata, f, indent=2)

            # Phase 2: save actual model weights with joblib/pickle
            logger.info("Model metadata saved to %s", meta_path)
            return True

        except Exception as e:
            logger.error("Failed to save model: %s", e)
            return False

    def load_model(self, path: Optional[str] = None) -> bool:
        """
        Load model metadata and weights from disk.

        Args:
            path: Directory or file path. Defaults to config's model_save_dir.

        Returns:
            ``True`` if loaded successfully.
        """
        if path is None:
            path = get_config().ai.model_save_dir

        try:
            meta_path = Path(path) / "signal_model_meta.json"
            if not meta_path.exists():
                logger.warning("No model metadata found at %s", meta_path)
                return False

            with open(meta_path, "r") as f:
                metadata = json.load(f)

            self._model_version = metadata.get("model_version", "unknown")
            self._mode = metadata.get("mode", self._mode)
            self._trained_at = metadata.get("trained_at")
            self._training_samples = metadata.get("training_samples", 0)
            self._feature_names = metadata.get("feature_names", [])

            # Phase 2: load actual model weights
            logger.info("Model metadata loaded from %s (version=%s)",
                        meta_path, self._model_version)
            return True

        except Exception as e:
            logger.error("Failed to load model: %s", e)
            return False

    # ─── Info ──────────────────────────────────────────────────────

    def get_model_info(self) -> Dict:
        """
        Return model metadata for dashboard / logging.

        Returns:
            Dict with model version, mode, training status, etc.
        """
        return {
            "model_version": self._model_version,
            "mode": self._mode,
            "has_trained_model": self._model is not None,
            "trained_at": self._trained_at,
            "training_samples": self._training_samples,
            "n_features": len(self._feature_names) if self._feature_names else 0,
            "scoring_method": "heuristic" if self._model is None else "ml_model",
        }
