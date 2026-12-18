# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Market Analysis Package

Provides technical indicators, market structure analysis (SMC),
data management, and multi-timeframe coordination.

Modules:
    indicators      Pure math indicator calculations (no side effects)
    market_structure  SMC analysis: swings, BOS, CHoCH, OB, FVG
    data_manager    Candle data fetching, caching, gap detection
    mtf_engine      Multi-timeframe bias and confluence engine
"""

from market.indicators import (
    sma,
    ema,
    rsi,
    macd,
    bollinger_bands,
    atr,
    adx,
    stochastic,
    pivot_points,
    vwap,
    ichimoku,
    fibonacci_levels,
)
from market.market_structure import MarketStructure
from market.data_manager import DataManager, get_data_manager
from market.mtf_engine import MultiTimeframeEngine, get_mtf_engine

__all__ = [
    # Indicators
    "sma",
    "ema",
    "rsi",
    "macd",
    "bollinger_bands",
    "atr",
    "adx",
    "stochastic",
    "pivot_points",
    "vwap",
    "ichimoku",
    "fibonacci_levels",
    # Classes
    "MarketStructure",
    "DataManager",
    "MultiTimeframeEngine",
    # Singletons
    "get_data_manager",
    "get_mtf_engine",
]
