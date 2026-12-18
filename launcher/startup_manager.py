# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""
NEXUS AUTO SYSTEM - Startup Manager

Validates the runtime environment before the system starts.
Checks Python version, directory structure, config files, and
dependencies. Logs warnings for missing optional packages but
does not crash — the system degrades gracefully.

استعمال (Usage):
    sm = StartupManager()
    ok, issues = sm.preflight()
    if not ok:
        print("Issues found:", issues)
"""

import logging
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from core.config import BASE_DIR, CONFIG_DIR, LOG_DIR, DATABASE_DIR

logger = logging.getLogger(__name__)


# ─── Required directories that must exist at startup ──────────────
REQUIRED_DIRS: List[Path] = [
    BASE_DIR,
    CONFIG_DIR,
    LOG_DIR,
    DATABASE_DIR,
    BASE_DIR / "agents",
    BASE_DIR / "strategies",
    BASE_DIR / "market",
    BASE_DIR / "trading",
    BASE_DIR / "browser",
    BASE_DIR / "dashboard",
]

# ─── Config files we expect (warning only if missing) ────────────
EXPECTED_CONFIG_FILES: List[str] = [
    "system.yaml",
    "strategies.yaml",
    "risk.yaml",
]

# ─── Dependencies grouped by importance ──────────────────────────
# (package_name, import_name, required)
DEPENDENCIES = [
    # ضروری پیکجز — بغیر ان کے سسٹم نہیں چلے گا
    ("pyyaml",              "yaml",           True),
    # ٹریڈنگ انجن — MT5 کنیکشن کے لیے
    ("MetaTrader5",         "MetaTrader5",    False),
    # براؤزر آٹومیشن — ویب اسکریپنگ کے لیے
    ("selenium",            "selenium",       False),
    # ڈیش بورڈ بیک اینڈ
    ("fastapi",             "fastapi",        False),
    ("uvicorn",             "uvicorn",        False),
    # ڈیٹا پروسیسنگ
    ("pandas",              "pandas",         False),
    ("numpy",               "numpy",          False),
    # ٹیکنیکل انڈیکیٹرز (TA-Lib or ta)
    ("ta",                  "ta",             False),
    # سسٹم مانیٹرنگ
    ("psutil",              "psutil",         False),
]


class StartupManager:
    """
    Manages the startup sequence and dependency checking for
    NEXUS AUTO SYSTEM.

    Methods:
        validate_environment()  — Python version, dirs, config files
        check_dependencies()    — Import checks for required packages
        preflight()             — Runs all checks, returns (ok, issues)

    Static helpers:
        check_python_version()        — Verify Python >= 3.9
        check_directory_structure()  — Verify required dirs exist
        check_config_files()         — Verify config files are readable
    """

    def __init__(self):
        self._issues: List[str] = []
        self._warnings: List[str] = []
        self._logger = logging.getLogger("startup_manager")

    # ─── Main preflight entry point ───────────────────────────────

    def preflight(self) -> Tuple[bool, List[str]]:
        """
        Run all pre-flight checks and return a summary.

        Returns:
            (ok, issues) — ok is False only if a CRITICAL check fails.
            issues contains human-readable descriptions of every
            problem found (warnings included).
        """
        self._issues.clear()
        self._warnings.clear()

        self._logger.info("Running pre-flight checks...")

        # ---- بیک وقت سب چیک کریں ----
        self.validate_environment()
        self.check_dependencies()

        all_messages = self._issues + self._warnings

        if all_messages:
            self._logger.warning(
                f"Preflight found {len(all_messages)} item(s) "
                f"({len(self._issues)} critical, {len(self._warnings)} warnings)"
            )
            for msg in all_messages:
                self._logger.warning(f"  ⚠  {msg}")
        else:
            self._logger.info("All pre-flight checks passed")

        ok = len(self._issues) == 0
        return ok, all_messages

    # ─── Environment Validation ───────────────────────────────────

    def validate_environment(self) -> None:
        """
        Check the runtime environment:
        - Python version >= 3.9
        - Required directory structure
        - Config files are readable
        """
        version_ok, version_msg = self.check_python_version()
        if not version_ok:
            self._issues.append(version_msg)

        dir_issues = self.check_directory_structure()
        self._issues.extend(dir_issues)

        config_issues = self.check_config_files()
        self._warnings.extend(config_issues)  # config issues are warnings, not blockers

    # ─── Dependency Checking ──────────────────────────────────────

    def check_dependencies(self) -> List[str]:
        """
        Attempt to import key packages. Logs warnings for missing
        optional packages but does not crash.

        Returns:
            List of warning strings for missing packages.
        """
        missing_optional: List[str] = []
        missing_required: List[str] = []

        for package_name, import_name, required in DEPENDENCIES:
            try:
                __import__(import_name)
            except ImportError:
                if required:
                    missing_required.append(package_name)
                else:
                    missing_optional.append(package_name)

        if missing_required:
            msg = (
                f"Required package(s) missing: {', '.join(missing_required)}. "
                f"Install with: pip install {' '.join(missing_required)}"
            )
            self._issues.append(msg)
            self._logger.error(msg)

        if missing_optional:
            msg = (
                f"Optional package(s) not installed: {', '.join(missing_optional)}. "
                f"Some features will be disabled. "
                f"Install with: pip install {' '.join(missing_optional)}"
            )
            self._warnings.append(msg)
            self._logger.warning(msg)

        if not missing_required and not missing_optional:
            self._logger.info("All dependency checks passed")

        return self._warnings

    # ─── Static Check Methods ─────────────────────────────────────

    @staticmethod
    def check_python_version(min_version: Tuple[int, int] = (3, 9)) -> Tuple[bool, str]:
        """
        Verify the running Python version meets the minimum requirement.

        Args:
            min_version: Tuple of (major, minor), e.g. (3, 9)

        Returns:
            (ok, message) — ok=True if version is sufficient.
        """
        current = (sys.version_info.major, sys.version_info.minor)
        if current >= min_version:
            return True, f"Python {sys.version} (>= {min_version[0]}.{min_version[1]}) ✓"
        return False, (
            f"Python {sys.version_info.major}.{sys.version_info.minor} is below "
            f"required {min_version[0]}.{min_version[1]}. Please upgrade Python."
        )

    @staticmethod
    def check_directory_structure() -> List[str]:
        """
        Verify that all required directories exist.

        Returns:
            List of error strings for missing directories.
        """
        issues: List[str] = []
        for directory in REQUIRED_DIRS:
            if not directory.is_dir():
                issues.append(f"Missing directory: {directory}")
                # خود بخود ڈائریکٹری بنانا — auto-create if possible
                try:
                    directory.mkdir(parents=True, exist_ok=True)
                    logger.info(f"Auto-created missing directory: {directory}")
                    issues.pop()  # remove the issue since we fixed it
                except OSError as e:
                    logger.error(f"Cannot create directory {directory}: {e}")
        return issues

    @staticmethod
    def check_config_files(config_dir: Optional[Path] = None) -> List[str]:
        """
        Verify that expected config files exist and are readable.

        Args:
            config_dir: Override config directory (default: CONFIG_DIR from core)

        Returns:
            List of warning strings for missing/unreadable config files.
        """
        directory = config_dir or CONFIG_DIR
        warnings: List[str] = []

        if not directory.is_dir():
            warnings.append(f"Config directory does not exist: {directory}")
            return warnings

        for filename in EXPECTED_CONFIG_FILES:
            filepath = directory / filename
            if not filepath.exists():
                warnings.append(f"Config file not found: {filepath} (defaults will be used)")
            elif not filepath.is_file():
                warnings.append(f"Config path is not a file: {filepath}")
            else:
                # فائل پڑھنے کی کوشش کریں — try reading the file
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        f.read(1)  # just check readability, don't load
                except OSError as e:
                    warnings.append(f"Config file not readable: {filepath} ({e})")

        return warnings
