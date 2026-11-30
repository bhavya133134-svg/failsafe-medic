"""
monitors/service_monitor.py

Collects real state for configured services and returns it in the same
shape core/diagnosis.py.diagnose_service() expects. Read-only.
"""

from __future__ import annotations

from utils import system as sysutil


def get_service_state(name: str) -> dict:
    status = sysutil.get_service_status(name)
    return {
        "name": status.name,
        "installed": status.installed,
        "active": status.active,
        "active_state": status.active_state,
        "enabled_state": status.enabled_state,
        "sub_state": status.sub_state,
        "error": status.error,
    }


def get_all_service_states(service_names: list[str]) -> list[dict]:
    return [get_service_state(name) for name in service_names]
