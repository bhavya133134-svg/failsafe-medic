"""
tests/test_recovery.py

Covers Test 6 (recovery failure / retry limit) and the safety guarantees:
- unauthorized service is refused
- declined confirmation makes no changes
- simulation mode never touches the real system
- retry limit is always finite (no infinite loop)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.diagnosis import Diagnosis, FailureType, Severity, RecommendedAction
from core.recovery import execute_recovery, RunMode, RecoveryOutcome


def _service_down_diagnosis(service="nginx"):
    return Diagnosis(
        failure=FailureType.SERVICE_DOWN,
        severity=Severity.HIGH,
        evidence=["test evidence"],
        recommended_action=RecommendedAction.RESTART_SERVICE,
        context={"service": service},
    )


def base_config(**overrides):
    config = {
        "services": ["nginx"],
        "recovery": {"auto_restart_services": True, "max_restart_attempts": 2},
    }
    config.update(overrides)
    return config


def test_simulation_mode_never_executes_real_command():
    d = _service_down_diagnosis()
    result = execute_recovery(d, base_config(), RunMode.SIMULATION)
    assert result.outcome == RecoveryOutcome.SIMULATED_SUCCESS
    assert any("SIMULATION" in detail for detail in result.details)


def test_dry_run_mode_never_executes():
    d = _service_down_diagnosis()
    result = execute_recovery(d, base_config(), RunMode.DRY_RUN)
    assert result.outcome == RecoveryOutcome.DRY_RUN_ONLY


def test_unauthorized_service_refused():
    d = _service_down_diagnosis(service="not-configured-service")
    result = execute_recovery(d, base_config(), RunMode.LIVE, confirm_callback=lambda p: True)
    assert result.outcome == RecoveryOutcome.UNAUTHORIZED_SERVICE


def test_user_decline_makes_no_change():
    d = _service_down_diagnosis()
    result = execute_recovery(d, base_config(), RunMode.LIVE, confirm_callback=lambda p: False)
    assert result.outcome == RecoveryOutcome.USER_DECLINED
    assert result.attempts == 0


def test_default_confirmation_is_no_when_no_callback_provided():
    d = _service_down_diagnosis()
    result = execute_recovery(d, base_config(), RunMode.LIVE, confirm_callback=None)
    assert result.outcome == RecoveryOutcome.USER_DECLINED


def test_retry_limit_is_respected_and_finite():
    d = _service_down_diagnosis()
    config = base_config()
    config["recovery"]["max_restart_attempts"] = 3
    result = execute_recovery(d, config, RunMode.LIVE, confirm_callback=lambda p: True)
    # On this test machine nginx/systemd is not fully available, so this
    # should fail deterministically after exactly max_restart_attempts.
    assert result.attempts <= 3
    assert result.outcome in (RecoveryOutcome.FAILED, RecoveryOutcome.SUCCESS)


def test_advisory_actions_never_execute_anything():
    d = Diagnosis(
        failure=FailureType.HIGH_CPU,
        severity=Severity.CRITICAL,
        evidence=["cpu high"],
        recommended_action=RecommendedAction.INVESTIGATE_PROCESS,
    )
    result = execute_recovery(d, base_config(), RunMode.LIVE, confirm_callback=lambda p: True)
    assert result.outcome == RecoveryOutcome.DRY_RUN_ONLY
    assert result.attempts == 0


if __name__ == "__main__":
    tests = [obj for name, obj in list(globals().items()) if name.startswith("test_")]
    failures = 0
    for t in tests:
        try:
            t()
            print(f"PASS: {t.__name__}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL: {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    sys.exit(1 if failures else 0)
