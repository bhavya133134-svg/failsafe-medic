"""
core/verification.py

After a recovery action, re-check the relevant piece of system state and
decide the final incident status.

Final states:
  RECOVERED
  PARTIALLY_RECOVERED
  RECOVERY_FAILED
  MANUAL_INTERVENTION_REQUIRED
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from core.diagnosis import Diagnosis, FailureType
from core.recovery import RecoveryOutcome, RecoveryResult, RunMode
from utils import system as sysutil
from utils.formatting import recovery_label


class FinalStatus(str, Enum):
    RECOVERED = "RECOVERED"
    PARTIALLY_RECOVERED = "PARTIALLY_RECOVERED"
    RECOVERY_FAILED = "RECOVERY_FAILED"
    MANUAL_INTERVENTION_REQUIRED = "MANUAL_INTERVENTION_REQUIRED"
    NOT_APPLICABLE = "NOT_APPLICABLE"  # nothing was wrong to begin with


@dataclass
class VerificationResult:
    checks: dict = field(default_factory=dict)
    final_status: FinalStatus = FinalStatus.NOT_APPLICABLE
    summary: str = ""

    def to_dict(self) -> dict:
        return {
            "checks": dict(self.checks),
            "final_status": self.final_status.value,
            "summary": self.summary,
        }


def verify(
    diagnosis: Diagnosis,
    recovery_result: RecoveryResult,
    mode: RunMode,
) -> VerificationResult:
    checks: dict = {}

    # Nothing was wrong -> nothing to verify.
    if diagnosis.failure == FailureType.NONE:
        return VerificationResult(checks=checks, final_status=FinalStatus.NOT_APPLICABLE,
                                   summary="No failure was present; verification not required.")

    # Advisory-only outcomes are never "recovered" automatically -- they were
    # never meant to change the system, so they are reported honestly as
    # requiring manual follow-through, not as recovered.
    advisory_outcomes = {
        RecoveryOutcome.DRY_RUN_ONLY,
        RecoveryOutcome.NO_ACTION_AVAILABLE,
    }

    # Advisory-only recommended actions (investigate/alert/cleanup suggestions)
    # are never "recovered" by FailSafe Medic itself -- not even in
    # simulation -- because no corrective action was actually taken. This
    # check runs before the mode-specific branches so simulation and real
    # runs report this consistently and honestly.
    if diagnosis.recommended_action.value not in ("restart_service",):
        checks["action_type"] = "advisory_only"
        return VerificationResult(
            checks=checks,
            final_status=FinalStatus.MANUAL_INTERVENTION_REQUIRED,
            summary="Recommended action is advisory only; a human must act. "
                     "(This is expected/safe behavior, not a bug.)",
        )

    if mode == RunMode.SIMULATION:
        if recovery_result.outcome == RecoveryOutcome.SIMULATED_SUCCESS:
            checks["simulated_check"] = "PASS"
            return VerificationResult(
                checks=checks,
                final_status=FinalStatus.RECOVERED,
                summary="Simulated recovery completed successfully (no real system change was made).",
            )
        checks["simulated_check"] = "N/A"
        return VerificationResult(
            checks=checks,
            final_status=FinalStatus.MANUAL_INTERVENTION_REQUIRED,
            summary="Simulation did not produce a recovery action.",
        )

    if recovery_result.outcome in advisory_outcomes:
        checks["action_type"] = "advisory_only"
        return VerificationResult(
            checks=checks,
            final_status=FinalStatus.MANUAL_INTERVENTION_REQUIRED,
            summary="Recommended action is advisory only; a human must act. "
                     "(This is expected/safe behavior, not a bug.)",
        )

    if recovery_result.outcome in (RecoveryOutcome.UNAUTHORIZED_SERVICE, RecoveryOutcome.USER_DECLINED):
        checks["authorized"] = "NO"
        return VerificationResult(
            checks=checks,
            final_status=FinalStatus.MANUAL_INTERVENTION_REQUIRED,
            summary=f"{recovery_label(recovery_result.outcome.value)}.",
        )

    if recovery_result.outcome == RecoveryOutcome.FAILED:
        checks["recovery_attempted"] = "YES"
        checks["recovery_succeeded"] = "NO"
        return VerificationResult(
            checks=checks,
            final_status=FinalStatus.RECOVERY_FAILED,
            summary=f"Recovery failed after {recovery_result.attempts} attempt(s). "
                     f"Manual administrator intervention required.",
        )

    # RunMode.LIVE + RecoveryOutcome.SUCCESS -> actually re-check the service.
    if recovery_result.outcome == RecoveryOutcome.SUCCESS:
        service_name = diagnosis.context.get("service")
        if service_name:
            status = sysutil.get_service_status(service_name)
            checks["service_active"] = "YES" if status.active else "NO"
            checks["active_state"] = status.active_state

            if status.active:
                return VerificationResult(
                    checks=checks,
                    final_status=FinalStatus.RECOVERED,
                    summary=f"Service '{service_name}' is active after restart. Recovery verified.",
                )
            else:
                return VerificationResult(
                    checks=checks,
                    final_status=FinalStatus.PARTIALLY_RECOVERED,
                    summary=f"Restart command succeeded but '{service_name}' is not reporting active "
                             f"(state={status.active_state}). Further investigation recommended.",
                )
        # No service context (shouldn't normally happen for SUCCESS outcome)
        return VerificationResult(
            checks=checks,
            final_status=FinalStatus.RECOVERED,
            summary="Recovery action reported success.",
        )

    # Fallback
    return VerificationResult(
        checks=checks,
        final_status=FinalStatus.MANUAL_INTERVENTION_REQUIRED,
        summary="Unable to determine verification outcome automatically.",
    )
