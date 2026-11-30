"""
utils/logger.py

Structured incident logging.

Every recorded real incident is written as:
  - a JSON file under logs/incidents/<incident_id>.json   (machine-readable)
  - an appended line in logs/incidents.log                 (human-readable)

Also configures Python's standard `logging` module for application-level
diagnostics (separate from incident records), written to logs/app.log.
"""

from __future__ import annotations

import fcntl
import json
import logging
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
LOGS_DIR = BASE_DIR / "logs"
INCIDENTS_DIR = LOGS_DIR / "incidents"
APP_LOG_PATH = LOGS_DIR / "app.log"
INCIDENTS_HUMAN_LOG = LOGS_DIR / "incidents.log"
COUNTER_FILE = LOGS_DIR / ".incident_counter"
INCIDENT_ID = re.compile(r"INC-([0-9]{4})-([0-9]+)", re.IGNORECASE)


def _ensure_dirs() -> None:
    INCIDENTS_DIR.mkdir(parents=True, exist_ok=True)


def get_app_logger() -> logging.Logger:
    _ensure_dirs()
    logger = logging.getLogger("failsafe_medic")
    if logger.handlers:
        return logger  # already configured
    logger.setLevel(logging.INFO)

    file_handler = logging.FileHandler(APP_LOG_PATH, encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logger.addHandler(file_handler)
    logger.propagate = False
    return logger


def _to_jsonable(obj: Any) -> Any:
    """Recursively convert dataclasses / nested structures into JSON-safe data."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: _to_jsonable(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(v) for v in obj]
    if isinstance(obj, datetime):
        return obj.isoformat()
    return obj


def next_incident_id() -> str:
    """Allocate a yearly ID, padding the sequence to at least four digits."""
    _ensure_dirs()
    with COUNTER_FILE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        year = datetime.now().year
        count = 0
        try:
            data = json.loads(COUNTER_FILE.read_text())
            if data["year"] == year and type(data["count"]) is int:
                count = max(0, data["count"])
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            pass

        # Recover from a missing counter or a counter that would reuse a saved ID.
        if count == 0 or (INCIDENTS_DIR / f"INC-{year}-{count + 1:04d}.json").exists():
            sequences = (
                int(match[2])
                for path in INCIDENTS_DIR.glob(f"INC-{year}-*.json")
                if (match := INCIDENT_ID.fullmatch(path.stem))
            )
            count = max(count, max(sequences, default=0))
        count += 1
        pending = COUNTER_FILE.with_suffix(".tmp")
        pending.write_text(json.dumps({"year": year, "count": count}))
        pending.replace(COUNTER_FILE)
        return f"INC-{year}-{count:04d}"


def save_incident(incident: dict) -> Path:
    """
    Persist a single incident record as JSON and append a one-line summary
    to the human-readable incident log. Returns the path to the JSON file.
    """
    _ensure_dirs()
    incident_id = incident.get("incident_id", "INC-UNKNOWN")
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", incident_id)
    path = INCIDENTS_DIR / f"{safe_id}.json"

    jsonable = _to_jsonable(incident)
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(jsonable, indent=2, default=str))
    pending.replace(path)

    timestamp = incident.get("closed_at") or incident.get("last_seen") or incident.get("timestamp", "")
    summary_line = (
        f"{timestamp} | {incident_id} | "
        f"{incident.get('scenario', 'unknown')} | "
        f"severity={incident.get('severity', 'unknown')} | "
        f"status={incident.get('final_status', 'unknown')}\n"
    )
    with open(INCIDENTS_HUMAN_LOG, "a", encoding="utf-8") as f:
        f.write(summary_line)

    return path


def record_observation(record: dict, check_type: str, target: str, observed_at: float) -> str | None:
    """Update or close the latest incident for one monitored resource."""
    _ensure_dirs()
    with (INCIDENTS_DIR / ".observations.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = next(
            (incident for incident in list_incidents(real_faults_only=True)
             if incident.get("check_type") == check_type and incident.get("target") == target),
            None,
        )
        if previous and observed_at < previous.get("last_observed_epoch", 0):
            return None
        active = previous if previous and previous.get("lifecycle") == "OPEN" else None

        healthy = record["incident_type"] == "NONE"
        if healthy and not active:
            return None

        timestamp = record["timestamp"]
        if healthy:
            updated = {
                **active,
                "lifecycle": "CLOSED",
                "closed_at": timestamp,
                "final_status": "RECOVERED",
                "verification": {
                    "checks": {"healthy_follow_up": True},
                    "summary": "A follow-up check confirmed the fault cleared.",
                    "final_status": "RECOVERED",
                },
            }
        else:
            first_seen = active["first_seen"] if active else timestamp
            updated = {
                **record,
                "incident_id": active["incident_id"] if active else next_incident_id(),
                "check_type": check_type,
                "target": target,
                "timestamp": first_seen,
                "first_seen": first_seen,
                "last_seen": timestamp,
                "times_detected": (active.get("times_detected", 0) if active else 0) + 1,
                "lifecycle": "OPEN",
            }
            if record["final_status"] == "RECOVERED":
                updated.update(lifecycle="CLOSED", closed_at=now_iso())

        updated["last_observed_epoch"] = observed_at
        if active:
            updated["timeline"] = [*active.get("timeline", []), *record["timeline"]]
            if healthy:
                updated["timeline"].append({"timestamp": timestamp, "event": "Follow-up check confirmed the fault cleared."})
            updated["duration_seconds"] = round(active.get("duration_seconds", 0) + record["duration_seconds"], 3)
        save_incident(updated)
        return updated["incident_id"]


def list_incidents(*, real_faults_only: bool = False) -> list[dict]:
    """Return all saved incidents, most recent first."""
    _ensure_dirs()
    incidents = []
    for path in INCIDENTS_DIR.glob("INC-*.json"):
        match = INCIDENT_ID.fullmatch(path.stem)
        if not match:
            continue
        incident = load_incident(path.stem)
        if incident is None or (real_faults_only and not _is_real_fault(incident)):
            continue
        incident["incident_id"] = path.stem
        incidents.append(((int(match[1]), int(match[2])), incident))
    incidents.sort(key=lambda entry: entry[0], reverse=True)
    return [incident for _, incident in incidents]


def is_simulated(mode: str, source: str) -> bool:
    return mode == "SIMULATION" or source in ("Failure Simulator", "CLI --simulate")


def _is_real_fault(incident: dict) -> bool:
    # Older simulator dry-runs have the same mode as live diagnosis.
    return (
        not is_simulated(incident.get("mode", ""), incident.get("detection_source", ""))
        and incident.get("incident_type") != "NONE"
        and incident.get("final_status") != "NOT_APPLICABLE"
    )


def load_incident(incident_id: str) -> dict | None:
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", incident_id)
    path = INCIDENTS_DIR / f"{safe_id}.json"
    if not path.exists():
        return None
    try:
        incident = json.loads(path.read_text())
        return incident if isinstance(incident, dict) else None
    except Exception:
        return None


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
