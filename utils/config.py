"""
utils/config.py

Loads config/config.json with safe fallback defaults, so a missing or
malformed config file never crashes the application. Safe mode for
simulation is always defaulted to True.
"""

from __future__ import annotations

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "config.json"

DEFAULT_CONFIG = {
    "monitoring_interval": 10,
    "services": ["ssh", "nginx", "mysql"],
    "thresholds": {
        "cpu_warning": 80,
        "cpu_critical": 90,
        "memory_warning": 80,
        "disk_warning": 80,
        "disk_critical": 90,
    },
    "recovery": {
        "auto_restart_services": False,
        "max_restart_attempts": 2,
    },
    "simulation": {
        "safe_mode": True,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: Path | None = None) -> dict:
    config_path = path or CONFIG_PATH
    if not config_path.exists():
        return json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy

    try:
        user_config = json.loads(config_path.read_text())
    except Exception:
        # Malformed config -- fall back to defaults rather than crashing.
        return json.loads(json.dumps(DEFAULT_CONFIG))

    merged = _deep_merge(DEFAULT_CONFIG, user_config)
    # Safety: simulation safe_mode can never be turned off via config file.
    merged.setdefault("simulation", {})["safe_mode"] = True
    return merged
