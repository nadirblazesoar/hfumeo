"""
NEXUS AUTO SYSTEM - Browser Module

Provides Chrome browser management (powered by DrissionPage) and web
scrapers for TradingView, ForexFactory, investing.com, WhatsApp Web,
and social media.
"""

from browser.chrome_manager import ChromeManager
from browser.tradingview import TradingViewScraper
from browser.forexfactory import ForexFactoryScraper
from browser.investing import InvestingScraper
from browser.whatsapp import WhatsAppNotifier
from browser.social_media import SocialMediaScraper

__all__ = [
    "ChromeManager",
    "TradingViewScraper",
    "ForexFactoryScraper",
    "InvestingScraper",
    "WhatsAppNotifier",
    "SocialMediaScraper",
]
