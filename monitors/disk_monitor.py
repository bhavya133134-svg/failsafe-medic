"""
monitors/disk_monitor.py

Collects real disk usage information, in the shape expected by
core/diagnosis.py.diagnose_disk(). Read-only (uses df/du only).
"""

from __future__ import annotations

from utils import system as sysutil


def get_disk_state(mount: str = "/", include_large_paths: bool = False) -> dict:
    try:
        disk = sysutil.get_disk_usage(mount, strict=True)
    except sysutil.ProbeError as exc:
        return {"available": False, "mount": mount, "error": str(exc)}
    if disk is None:
        return {"available": False, "mount": mount}

    state = {
        "available": True,
        "mount": disk.mount,
        "filesystem": disk.filesystem,
        "total": disk.total,
        "used": disk.used,
        "free": disk.available,
        "percent_used": disk.percent_used,
    }

    if include_large_paths:
        state["large_paths"] = sysutil.get_large_paths(mount, top_n=5)

    return state
