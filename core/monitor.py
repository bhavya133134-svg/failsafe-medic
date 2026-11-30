"""
core/monitor.py

The orchestrator. Implements the central pipeline required by the
project spec:

    MONITOR -> DETECT -> DIAGNOSE -> DECIDE -> RECOVER -> VERIFY -> LOG -> REPORT

Both real monitoring results (monitors/*.py) and simulated incidents
(core/simulator.py) are fed through the exact same
run_incident_pipeline() function, since they share the same state shape.
This is the key architectural requirement: the simulator is not a
separate toy path, it exercises the real pipeline.

Each run also builds a timestamped Timeline of pipeline stages (detection
started, diagnosis complete, recovery attempted, verified, ...), so a
single incident's internal sequence of events can be displayed or
reported on, not just its final outcome.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime

from core import diagnosis as diag
from core.recovery import RunMode, execute_recovery, plan_recovery
from core.verification import verify
from utils.logger import is_simulated, now_iso, record_observation


@dataclass
class PipelineResult:
    incident_id: str | None
    scenario: str
    diagnosis: diag.Diagnosis
    recovery_plan: object
    recovery_result: object | None
    verification_result: object | None
    mode: RunMode
    timeline: list = field(default_factory=list)
    final_status: str = "NOT_EXECUTED"


class _Timeline:
    """Collects timestamped events during a single pipeline run."""

    def __init__(self):
        self._events: list[dict] = []

    def record(self, event: str) -> None:
        self._events.append({
            "timestamp": now_iso(),
            "time": datetime.now().strftime("%H:%M:%S"),
            "epoch": time.time(),
            "event": event,
        })

    def as_list(self) -> list[dict]:
        return list(self._events)

    def duration_seconds(self) -> float:
        if len(self._events) < 2:
            return 0.0
        return round(self._events[-1]["epoch"] - self._events[0]["epoch"], 3)


def diagnose_state(check_type: str, state: dict, config: dict) -> diag.Diagnosis:
    """Route a state dict to the correct diagnosis function by check_type."""
    thresholds = config.get("thresholds", {})

    if state.get("available") is False or state.get("error"):
        return diag.Diagnosis(
            failure=diag.FailureType.UNKNOWN,
            severity=diag.Severity.LOW,
            evidence=[state.get("error") or "Reading unavailable."],
            recommended_action=diag.RecommendedAction.MANUAL_REVIEW,
        )

    if check_type == "service":
        return diag.diagnose_service(state)
    if check_type == "cpu":
        return diag.diagnose_cpu(
            state.get("cpu_percent", 0.0), thresholds, state.get("top_processes")
        )
    if check_type == "disk":
        return diag.diagnose_disk(
            state.get("percent_used", 0), thresholds,
            mount=state.get("mount", "/"), large_paths=state.get("large_paths"),
        )
    if check_type == "network":
        return diag.diagnose_network(state)

    return diag.Diagnosis(
        failure=diag.FailureType.UNKNOWN,
        severity=diag.Severity.LOW,
        evidence=[f"Unrecognized check type '{check_type}'."],
        recommended_action=diag.RecommendedAction.MANUAL_REVIEW,
    )


def run_incident_pipeline(
    scenario_name: str,
    check_type: str,
    state: dict,
    config: dict,
    mode: RunMode,
    detection_source: str,
    confirm_callback=None,
    execute: bool = True,
) -> PipelineResult:
    """
    Run the full DETECT -> DIAGNOSE -> DECIDE -> RECOVER -> VERIFY -> LOG
    pipeline for one check. Real faults update an incident until recovery
    is verified. Healthy follow-ups close an existing incident. Simulator
    runs return their results without allocating or saving an incident.

    `execute=False` stops after producing the recovery plan (used for the
    "Diagnose System" menu option, which should not trigger recovery).
    """
    observed_at = time.time()
    observed_on = now_iso()
    timeline = _Timeline()
    timeline.record(f"Detection started ({detection_source})")

    diagnosis = diagnose_state(check_type, state, config)
    timeline.record(f"Diagnosis complete: {diagnosis.failure.value} (severity={diag.severity_label(diagnosis.severity)})")

    recovery_plan = plan_recovery(diagnosis, config)
    timeline.record(f"Recovery planned: {recovery_plan.action}")

    recovery_result = None
    verification_result = None

    available = state.get("available") is not False and not state.get("error")
    if execute and available:
        if diagnosis.failure != diag.FailureType.NONE:
            timeline.record("Recovery evaluation started")
        recovery_result = execute_recovery(diagnosis, config, mode, confirm_callback=confirm_callback)
        timeline.record(f"Recovery outcome: {recovery_result.outcome.value}")

        verification_result = verify(diagnosis, recovery_result, mode)
        timeline.record(f"Verification complete: {verification_result.final_status.value}")

    if verification_result is not None:
        final_status_value = verification_result.final_status.value
    elif diagnosis.failure == diag.FailureType.NONE:
        # Read-only check (e.g. Diagnose System) found nothing wrong -- this
        # is a healthy result, not an unexecuted one. Saying NOT_EXECUTED
        # here would misleadingly suggest something needed to happen and
        # didn't.
        final_status_value = "NOT_APPLICABLE"
        timeline.record("No issue found; no recovery necessary.")
    else:
        # A real problem was found but this run was diagnosis-only
        # (execute=False), so recovery genuinely was not attempted.
        final_status_value = "NOT_EXECUTED"

    incident_record = {
        "timestamp": observed_on,
        "scenario": scenario_name,
        "incident_type": diagnosis.failure.value,
        "detection_source": detection_source,
        "mode": mode.value,
        "system_state": state,
        "diagnosis": diagnosis.to_dict(),
        "detected_symptoms": list(diagnosis.evidence),
        "root_cause": diag.root_cause_text(diagnosis),
        "recovery_plan": recovery_plan.to_dict(),
        "recovery_result": recovery_result.to_dict() if recovery_result else None,
        "verification": verification_result.to_dict() if verification_result else None,
        "severity": diagnosis.severity.value,
        "severity_label": diag.severity_label(diagnosis.severity),
        "timeline": timeline.as_list(),
        "duration_seconds": timeline.duration_seconds(),
        "final_status": final_status_value,
    }
    incident_id = None
    if available and not is_simulated(mode.value, detection_source):
        if check_type == "service":
            target = state.get("name", "").removesuffix(".service")
            available = bool(state.get("installed") and target)
        else:
            target = state.get("mount", "/") if check_type == "disk" else check_type
        if available:
            latest_check = time.time() if final_status_value == "RECOVERED" else observed_at
            incident_id = record_observation(incident_record, check_type, target, latest_check)
            if incident_id and diagnosis.failure == diag.FailureType.NONE:
                final_status_value = "RECOVERED"
                timeline.record("Follow-up check confirmed the fault cleared.")

    return PipelineResult(
        incident_id=incident_id,
        scenario=scenario_name,
        diagnosis=diagnosis,
        recovery_plan=recovery_plan,
        recovery_result=recovery_result,
        verification_result=verification_result,
        mode=mode,
        timeline=timeline.as_list(),
        final_status=final_status_value,
    )
