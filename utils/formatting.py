"""
utils/formatting.py

Terminal presentation helpers.

- Uses ANSI colors when the output stream is a real terminal that likely
  supports them; falls back to plain text (with ASCII-safe status words)
  otherwise, so the application never depends on color to be usable.
- Central place for status icons/wording so the whole app is consistent.
"""

from __future__ import annotations

import os
import sys


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FAILSAFE_FORCE_COLOR"):
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


COLOR_ENABLED = _supports_color()


class C:
    RESET = "\033[0m" if COLOR_ENABLED else ""
    BOLD = "\033[1m" if COLOR_ENABLED else ""
    DIM = "\033[2m" if COLOR_ENABLED else ""
    RED = "\033[31m" if COLOR_ENABLED else ""
    GREEN = "\033[32m" if COLOR_ENABLED else ""
    YELLOW = "\033[33m" if COLOR_ENABLED else ""
    BLUE = "\033[34m" if COLOR_ENABLED else ""
    CYAN = "\033[36m" if COLOR_ENABLED else ""
    MAGENTA = "\033[35m" if COLOR_ENABLED else ""


def status_icon(level: str) -> str:
    level = level.upper()
    if level in ("HEALTHY", "OK", "RUNNING", "ACTIVE", "RECOVERED", "PASS", "SUCCESS",
                 "NONE", "LOW", "ONLINE"):
        return f"{C.GREEN}\u2713{C.RESET}"  # checkmark
    if level in ("WARNING", "WARN", "DEGRADED", "PARTIALLY_RECOVERED", "MEDIUM", "INACTIVE"):
        return f"{C.YELLOW}\u26a0{C.RESET}"  # warning triangle-ish
    if level in ("CRITICAL", "FAILED", "DOWN", "ERROR", "RECOVERY_FAILED",
                 "MANUAL_INTERVENTION_REQUIRED", "HIGH", "OFFLINE"):
        return f"{C.RED}\u2717{C.RESET}"  # cross
    return f"{C.DIM}?{C.RESET}"


def status_word(level: str) -> str:
    """Colored status word, safe to print even without color support."""
    level_upper = level.upper()
    icon = status_icon(level_upper)
    color = {
        "HEALTHY": C.GREEN, "OK": C.GREEN, "RUNNING": C.GREEN, "ACTIVE": C.GREEN,
        "RECOVERED": C.GREEN, "PASS": C.GREEN, "SUCCESS": C.GREEN,
        "NONE": C.GREEN, "LOW": C.GREEN, "ONLINE": C.GREEN,
        "WARNING": C.YELLOW, "WARN": C.YELLOW, "DEGRADED": C.YELLOW, "INACTIVE": C.YELLOW,
        "PARTIALLY_RECOVERED": C.YELLOW, "MEDIUM": C.YELLOW,
        "CRITICAL": C.RED, "FAILED": C.RED, "DOWN": C.RED, "ERROR": C.RED,
        "RECOVERY_FAILED": C.RED, "MANUAL_INTERVENTION_REQUIRED": C.RED, "HIGH": C.RED,
        "OFFLINE": C.RED,
    }.get(level_upper, C.DIM)
    return f"{icon} {color}{level_upper}{C.RESET}"


def header(title: str, width: int = 54, char: str = "=") -> str:
    line = char * width
    centered = title.center(width)
    return f"{C.BOLD}{line}\n{centered}\n{line}{C.RESET}"


def section(title: str, width: int = 54, char: str = "-") -> str:
    pad_total = max(0, width - len(title) - 2)
    left = char * (pad_total // 2)
    right = char * (pad_total - pad_total // 2)
    return f"{C.BOLD}{left} {title} {right}{C.RESET}"


def kv_line(key: str, value: str, key_width: int = 15) -> str:
    return f"{key.ljust(key_width)}: {value}"


def bar(percent: float, width: int = 20, invert: bool = False) -> str:
    """
    Renders a percentage as a filled/empty bar with threshold coloring.
    invert=False (default): higher percent = worse (e.g. CPU/disk usage) ->
        red at >=90%, yellow at >=75%, green otherwise.
    invert=True: higher percent = better (e.g. % of services active) ->
        green at >=90%, yellow at >=75%, red otherwise.
    """
    percent = max(0.0, min(100.0, percent))
    filled = int(round((percent / 100) * width))
    empty = width - filled
    if invert:
        if percent >= 90:
            color = C.GREEN
        elif percent >= 75:
            color = C.YELLOW
        else:
            color = C.RED
    else:
        if percent >= 90:
            color = C.RED
        elif percent >= 75:
            color = C.YELLOW
        else:
            color = C.GREEN
    return f"{color}{'#' * filled}{C.RESET}{'.' * empty} {percent:5.1f}%"


def divider(width: int = 54, char: str = "=") -> str:
    return char * width


def alert(message: str, level: str = "CRITICAL") -> str:
    icon = "\u26a0" if level != "CRITICAL" else "\u26a0"
    color = C.RED if level == "CRITICAL" else C.YELLOW
    return f"{color}{C.BOLD}{icon} {level}: {message}{C.RESET}"


RECOVERY_LABELS = {
    "NOT_EXECUTED": "Recovery not attempted",
    "NOT_ATTEMPTED": "Recovery not attempted",
    "USER_DECLINED": "Restart declined",
    "DRY_RUN_ONLY": "Recovery not attempted (dry run or advisory)",
    "NO_ACTION_AVAILABLE": "No recovery action available",
    "UNAUTHORIZED_SERVICE": "Restart blocked",
    "SIMULATED_SUCCESS": "Simulated recovery succeeded",
    "SUCCESS": "Restart succeeded",
    "FAILED": "Recovery failed",
    "RECOVERED": "Recovered",
    "PARTIALLY_RECOVERED": "Partially recovered",
    "RECOVERY_FAILED": "Recovery failed",
    "MANUAL_INTERVENTION_REQUIRED": "Manual follow-up needed",
    "NOT_APPLICABLE": "No recovery needed",
}


def recovery_label(status: str, outcome: str | None = None) -> str:
    if status == "MANUAL_INTERVENTION_REQUIRED" and outcome in (
        "USER_DECLINED", "UNAUTHORIZED_SERVICE", "DRY_RUN_ONLY",
    ):
        status = outcome
    return RECOVERY_LABELS.get(status, status.replace("_", " ").capitalize())


def incident_recovery_label(incident: dict) -> str:
    outcome = (incident.get("recovery_result") or {}).get("outcome")
    return recovery_label(incident.get("final_status", "Unknown"), outcome)


def incident_lifecycle(incident: dict) -> str:
    if not incident.get("lifecycle"):
        return "Untracked (legacy)"
    return incident["lifecycle"].capitalize()


def timeline_line(event: dict) -> str:
    when = event.get("timestamp") or event.get("time", "??:??:??")
    description = event.get("event", "")
    prefix, separator, status = description.partition(": ")
    if separator and prefix in ("Recovery outcome", "Verification complete"):
        description = f"{prefix}: {recovery_label(status)}"
    return f"{when}  {description}"


def incident_observation_lines(incident: dict) -> list[str]:
    if not incident.get("lifecycle"):
        return []
    lines = [
        f"State          : {incident_lifecycle(incident)}",
        f"First seen     : {incident['first_seen']}",
        f"Last seen      : {incident['last_seen']}",
        f"Times detected : {incident['times_detected']}",
    ]
    if incident.get("closed_at"):
        lines.append(f"Closed at      : {incident['closed_at']}")
    return lines
