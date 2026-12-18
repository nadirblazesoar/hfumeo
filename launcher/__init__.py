# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""NEXUS AUTO SYSTEM - Launcher Package

Entry point, startup validation, and system health watchdog.
"""
from .startup_manager import StartupManager
from .watchdog import Watchdog

__all__ = [
    "StartupManager",
    "Watchdog",
]
