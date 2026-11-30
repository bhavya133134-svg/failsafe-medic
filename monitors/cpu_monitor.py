"""
monitors/cpu_monitor.py

Collects real CPU usage + top process info, in the shape expected by
core/diagnosis.py.diagnose_cpu().
"""

from __future__ import annotations

from utils import system as sysutil


def get_cpu_state(sample_interval: float = 0.3, top_n: int = 5) -> dict:
    cpu_percent = sysutil.get_cpu_percent(sample_interval=sample_interval)
    if cpu_percent is None:
        return {"available": False, "error": "Unavailable"}

    processes = sysutil.get_top_cpu_processes(limit=top_n) if top_n else []
    top_processes = [
        {
            "pid": p.pid,
            "user": p.user,
            "cpu_percent": p.cpu_percent,
            "command": p.command,
        }
        for p in processes
    ]

    return {"cpu_percent": cpu_percent, "top_processes": top_processes}
