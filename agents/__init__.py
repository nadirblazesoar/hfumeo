"""
NEXUS AUTO SYSTEM - Agents Package

All system agents. Agents communicate ONLY through the EventBus and
StateManager — no agent ever imports another agent directly.

Startup order (by priority):
    0  - MonitoringAgent      (system health, first to start)
    10 - RiskAgent             (risk services must be ready)
    20 - MarketIntelligenceAgent (market data flow)
    30 - StrategyManagerAgent  (needs market data)
    40 - TradingAgent          (needs risk + execution services)
    50 - SocialMediaAgent      (lowest priority, non-critical)

Event flow (core trading loop):
    MarketIntelligenceAgent publishes MARKET_CANDLE
    -> StrategyManagerAgent evaluates strategies, publishes SIGNAL_GENERATED
    -> RiskAgent runs risk checks, publishes RISK_APPROVED
    -> TradingAgent forwards to ExecutionEngine
    -> ExecutionEngine publishes POSITION_OPENED / EXECUTION_FAILED
"""

from agents.monitoring_agent import MonitoringAgent
from agents.market_intelligence_agent import MarketIntelligenceAgent
from agents.strategy_manager_agent import StrategyManagerAgent
from agents.trading_agent import TradingAgent
from agents.risk_agent import RiskAgent
from agents.social_media_agent import SocialMediaAgent


__all__ = [
    "MonitoringAgent",
    "MarketIntelligenceAgent",
    "StrategyManagerAgent",
    "TradingAgent",
    "RiskAgent",
    "SocialMediaAgent",
]
