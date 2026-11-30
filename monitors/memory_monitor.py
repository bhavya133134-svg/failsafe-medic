"""
monitors/memory_monitor.py

Collects real memory usage information. Not a required failure scenario
on its own in this project, but used by the live dashboard and available
for future extension (e.g. HIGH_MEMORY diagnosis already modeled as a
FailureType).
"""

from __future__ import annotations

from utils import system as sysutil


def get_memory_state() -> dict:
    mem = sysutil.get_memory_info()
    if mem is None:
        return {"available": False}
    return {
        "available": True,
        "total_kb": mem.total_kb,
        "used_kb": mem.used_kb,
        "available_kb": mem.available_kb,
        "percent_used": mem.percent_used,
    }
