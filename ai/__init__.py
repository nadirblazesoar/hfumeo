"""
NEXUS AUTO SYSTEM - AI Module

Provides feature engineering, signal quality modeling, meta-labeling,
and (Phase 5) reinforcement learning for strategy selection.
"""

from ai.feature_engine import FeatureEngine
from ai.signal_model import SignalModel
from ai.meta_labeling import MetaLabeling
from ai.reinforcement import StrategySelector

__all__ = [
    "FeatureEngine",
    "SignalModel",
    "MetaLabeling",
    "StrategySelector",
]
