"""
core/recovery.py

The Recovery Engine.

Takes a Diagnosis and decides + (optionally) executes a recovery action,
according to policy:

- SIMULATION mode: never touches the real system. Always reports what
  *would* happen, using a synthetic but realistic outcome.
- DRY-RUN mode (real monitoring, no execution): shows exactly what would
  be run, does not execute it.
- REAL mode: executes only explicitly allowlisted actions, only on
  explicitly configured services, and only after interactive confirmation
  for anything that changes system state. Default answer to any
  confirmation prompt is "No".

Retry limits are enforced (max_restart_attempts from config) and an
infinite restart loop is structurally impossible: attempts are counted
per-incident and the loop always terminates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from core.diagnosis import Diagnosis, RecommendedAction
from utils import system as sysutil


class RecoveryOutcome(str, Enum):
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    SIMULATED_SUCCESS = "SIMULATED_SUCCESS"
    DRY_RUN_ONLY = "DRY_RUN_ONLY"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    UNAUTHORIZED_SERVICE = "UNAUTHORIZED_SERVICE"
    USER_DECLINED = "USER_DECLINED"
    NO_ACTION_AVAILABLE = "NO_ACTION_AVAILABLE"


@dataclass
class RecoveryResult:
    action: str
    outcome: RecoveryOutcome
    attempts: int = 0
    max_attempts: int = 1
    details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "outcome": self.outcome.value,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "details": list(self.details),
        }


class RunMode(str, Enum):
    SIMULATION = "SIMULATION"
    DRY_RUN = "DRY_RUN"
    LIVE = "LIVE"


def _describe_action(diagnosis: Diagnosis) -> str:
    action = diagnosis.recommended_action
    ctx = diagnosis.context
    mapping = {
        RecommendedAction.RESTART_SERVICE: f"Restart service '{ctx.get('service', 'unknown')}'",
        RecommendedAction.INVESTIGATE_PROCESS: "Investigate top CPU-consuming process (manual review)",
        RecommendedAction.SUGGEST_DISK_CLEANUP: "Recommend disk cleanup of safe, configured paths",
        RecommendedAction.SUGGEST_LOG_ROTATION: "Recommend log rotation / archival of old logs",
        RecommendedAction.CHECK_NETWORK_CONFIG: "Recommend manual network configuration check",
        RecommendedAction.ALERT_ADMIN: "Alert administrator",
        RecommendedAction.MANUAL_REVIEW: "Flag for manual review",
        RecommendedAction.NONE: "No action required",
    }
    return mapping.get(action, "Unknown action")


def plan_recovery(diagnosis: Diagnosis, config: dict) -> RecoveryResult:
    """
    Determine (without executing) the recovery action description and
    max attempt count for a diagnosis. Used by all modes to show the plan
    before doing anything.
    """
    description = _describe_action(diagnosis)
    max_attempts = config.get("recovery", {}).get("max_restart_attempts", 2)
    if diagnosis.recommended_action != RecommendedAction.RESTART_SERVICE:
        max_attempts = 1
    return RecoveryResult(action=description, outcome=RecoveryOutcome.NOT_ATTEMPTED,
                           max_attempts=max_attempts)


def execute_recovery(
    diagnosis: Diagnosis,
    config: dict,
    mode: RunMode,
    confirm_callback=None,
) -> RecoveryResult:
    """
    confirm_callback: optional callable(prompt: str) -> bool, used only in
    LIVE mode for actions that change system state. If not provided in
    LIVE mode, disruptive actions are treated as declined (fail safe).
    """
    result = plan_recovery(diagnosis, config)
    action = diagnosis.recommended_action
    allowed_services = set(config.get("services", []))
    auto_restart_enabled = config.get("recovery", {}).get("auto_restart_services", False)

    # ---- No action needed ------------------------------------------------
    if action == RecommendedAction.NONE:
        result.outcome = RecoveryOutcome.NO_ACTION_AVAILABLE
        result.details.append("System healthy for this check; no recovery necessary.")
        return result

    # ---- Advisory-only actions (never execute anything automatically) ----
    if action in (
        RecommendedAction.INVESTIGATE_PROCESS,
        RecommendedAction.SUGGEST_DISK_CLEANUP,
        RecommendedAction.SUGGEST_LOG_ROTATION,
        RecommendedAction.CHECK_NETWORK_CONFIG,
        RecommendedAction.ALERT_ADMIN,
        RecommendedAction.MANUAL_REVIEW,
    ):
        result.outcome = RecoveryOutcome.DRY_RUN_ONLY if mode != RunMode.SIMULATION else RecoveryOutcome.SIMULATED_SUCCESS
        result.details.append(
            "This action is advisory only in FailSafe Medic; no automatic "
            "system changes are made for this failure type."
        )
        return result

    # ---- restart_service: the one action FailSafe Medic can execute ------
    if action == RecommendedAction.RESTART_SERVICE:
        service_name = diagnosis.context.get("service", "")

        if mode == RunMode.SIMULATION:
            result.outcome = RecoveryOutcome.SIMULATED_SUCCESS
            result.attempts = 1
            result.details.append(f"[SIMULATION] Would restart '{service_name}'. No real change made.")
            return result

        if mode == RunMode.DRY_RUN:
            result.outcome = RecoveryOutcome.DRY_RUN_ONLY
            result.details.append(f"[DRY-RUN] Would run: systemctl restart {service_name}")
            return result

        # -------- LIVE mode from here on --------
        if service_name not in allowed_services:
            result.outcome = RecoveryOutcome.UNAUTHORIZED_SERVICE
            result.details.append(
                f"'{service_name}' is not in the configured services allowlist; "
                f"refusing to restart it automatically."
            )
            return result

        if not auto_restart_enabled:
            result.outcome = RecoveryOutcome.DRY_RUN_ONLY
            result.details.append(
                "auto_restart_services is disabled in configuration. "
                f"Would run: systemctl restart {service_name}"
            )
            return result

        prompt = f"REAL ACTION: Restart service '{service_name}'. This will affect the running system. Continue?"
        confirmed = confirm_callback(prompt) if confirm_callback else False
        if not confirmed:
            result.outcome = RecoveryOutcome.USER_DECLINED
            result.details.append("User did not confirm the real recovery action. No changes made.")
            return result

        attempts = 0
        max_attempts = result.max_attempts
        while attempts < max_attempts:
            attempts += 1
            cmd_result = sysutil.restart_service(service_name)
            if cmd_result.ok:
                result.outcome = RecoveryOutcome.SUCCESS
                result.attempts = attempts
                result.details.append(f"systemctl restart {service_name} succeeded on attempt {attempts}.")
                return result
            else:
                result.details.append(
                    f"Attempt {attempts} failed: {cmd_result.error or cmd_result.stderr or 'unknown error'}"
                )

        result.outcome = RecoveryOutcome.FAILED
        result.attempts = attempts
        result.details.append(
            f"Recovery failed after {attempts} attempt(s) (max {max_attempts}). "
            f"Manual administrator intervention required."
        )
        return result

    result.outcome = RecoveryOutcome.NO_ACTION_AVAILABLE
    result.details.append("No handler defined for this recommended action.")
    return result
