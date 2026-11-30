"""
core/report.py

Generates professional-looking incident reports (.txt and .json) from a
saved incident record, matching the format shown in the project spec.
"""

from __future__ import annotations

import json
from pathlib import Path

from utils import formatting as fmt

BASE_DIR = Path(__file__).resolve().parent.parent
REPORTS_DIR = BASE_DIR / "reports"

WIDTH = 54


def _line(char: str = "=") -> str:
    return char * WIDTH


def _center(text: str) -> str:
    return text.center(WIDTH)


def _section(title: str) -> str:
    pad = max(0, WIDTH - len(title) - 2)
    left = "-" * (pad // 2)
    right = "-" * (pad - pad // 2)
    return f"{left} {title} {right}"


def _format_system_state(state: dict) -> str:
    if not state:
        return "(no state recorded)"
    parts = []
    for key, value in state.items():
        if key in ("top_processes", "large_paths") and value:
            continue  # summarized separately below, avoid dumping raw structures
        parts.append(f"{key}={value}")
    return ", ".join(parts) if parts else "(no state recorded)"


def _format_timeline(timeline: list) -> str:
    if not timeline:
        return "(no timeline recorded)"
    return "\n".join(fmt.timeline_line(event) for event in timeline)


def build_text_report(incident: dict) -> str:
    ts = incident.get("timestamp", "")
    date_part, _, time_part = ts.partition("T") if "T" in ts else (ts, "", "")
    time_part = time_part.split("+")[0].split(".")[0] if time_part else ""

    diagnosis = incident.get("diagnosis", {}) or {}
    recovery_result = incident.get("recovery_result") or {}
    verification = incident.get("verification") or {}

    symptoms = incident.get("detected_symptoms") or diagnosis.get("evidence", [])
    evidence_lines = "\n".join(f"- {e}" for e in symptoms) or "- (none recorded)"
    detail_lines = "\n".join(f"- {d}" for d in recovery_result.get("details", [])) or "- (no recovery attempted)"

    severity_label = incident.get("severity_label", incident.get("severity", "unknown"))
    duration = incident.get("duration_seconds")
    duration_str = f"{duration}s" if duration is not None else "unknown"

    lines = [
        _line("="),
        _center("FAILSAFE MEDIC REPORT"),
        _line("="),
        "",
        f"Incident ID    : {incident.get('incident_id', 'unknown')}",
        f"Timestamp      : {date_part} {time_part}",
        f"Mode           : {incident.get('mode', 'unknown')}",
        f"Incident Type  : {incident.get('incident_type', diagnosis.get('failure', 'unknown'))}",
        f"Severity       : {severity_label}",
        f"Check time     : {duration_str}",
        *fmt.incident_observation_lines(incident),
        "",
        f"Scenario / Source: {incident.get('scenario', 'unknown')} ({incident.get('detection_source', 'unknown')})",
        "",
        _section("SYSTEM STATE"),
        "",
        _format_system_state(incident.get("system_state", {})),
        "",
        _section("DETECTED SYMPTOMS"),
        "",
        evidence_lines,
        "",
        _section("DIAGNOSIS"),
        "",
        f"Failure Type: {diagnosis.get('failure', 'unknown')}",
        "",
        _section("ROOT CAUSE / LIKELY CAUSE"),
        "",
        incident.get("root_cause", "(not determined)"),
        "",
        _section("ACTION TAKEN"),
        "",
        f"Planned: {(incident.get('recovery_plan') or {}).get('action', 'unknown')}",
        f"Attempts: {recovery_result.get('attempts', 0)} / {recovery_result.get('max_attempts', 0)}",
        "",
        "Details:",
        detail_lines,
        "",
        _section("RECOVERY RESULT"),
        "",
        f"Outcome: {fmt.recovery_label(recovery_result.get('outcome', 'NOT_ATTEMPTED'))}",
        "",
        _section("INCIDENT TIMELINE"),
        "",
        _format_timeline(incident.get("timeline", [])),
        "",
        _section("VERIFICATION"),
        "",
        f"Checks : {verification.get('checks', {}) or '(none)'}",
        f"Summary: {verification.get('summary', '(no verification performed)')}",
        "",
        _section("FINAL STATUS"),
        "",
        fmt.incident_recovery_label(incident),
        "",
        _line("="),
    ]
    return "\n".join(lines)


def save_report(incident: dict, formats: tuple[str, ...] = ("txt", "json")) -> list[Path]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    incident_id = incident.get("incident_id", "INC-UNKNOWN")
    saved_paths = []

    if "txt" in formats:
        text_path = REPORTS_DIR / f"{incident_id}.txt"
        text_path.write_text(build_text_report(incident))
        saved_paths.append(text_path)

    if "json" in formats:
        json_path = REPORTS_DIR / f"{incident_id}.json"
        json_path.write_text(json.dumps(incident, indent=2, default=str))
        saved_paths.append(json_path)

    return saved_paths
