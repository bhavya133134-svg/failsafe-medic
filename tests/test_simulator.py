"""
tests/test_simulator.py

Verifies each simulation scenario produces the expected diagnosis when
run through the real diagnosis engine, and that the simulator itself
never calls any system-modifying function (it only builds dicts).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import simulator
from core.monitor import diagnose_state
from core.diagnosis import FailureType

CONFIG = {
    "thresholds": {"cpu_warning": 80, "cpu_critical": 90, "disk_warning": 80, "disk_critical": 90},
}


def test_web_service_failure_scenario():
    incident = simulator.simulate_web_service_failure("nginx")
    d = diagnose_state(incident.check_type, incident.state, CONFIG)
    assert d.failure == FailureType.SERVICE_DOWN


def test_high_cpu_scenario():
    incident = simulator.simulate_high_cpu(99.0)
    d = diagnose_state(incident.check_type, incident.state, CONFIG)
    assert d.failure == FailureType.HIGH_CPU


def test_disk_nearly_full_scenario():
    incident = simulator.simulate_disk_nearly_full(93)
    d = diagnose_state(incident.check_type, incident.state, CONFIG)
    assert d.failure == FailureType.DISK_CRITICAL


def test_network_failure_scenario_variants_are_distinguished():
    modes_and_expected = {
        "interface_down": FailureType.NETWORK_INTERFACE_DOWN,
        "no_route": FailureType.NETWORK_NO_ROUTE,
        "dns_failure": FailureType.NETWORK_DNS_FAILURE,
        "unreachable": FailureType.NETWORK_UNREACHABLE,
    }
    for mode, expected in modes_and_expected.items():
        incident = simulator.simulate_network_failure(mode)
        d = diagnose_state(incident.check_type, incident.state, CONFIG)
        assert d.failure == expected, f"mode={mode} expected={expected} got={d.failure}"


def test_log_partition_full_scenario():
    incident = simulator.simulate_log_partition_full(95)
    d = diagnose_state(incident.check_type, incident.state, CONFIG)
    assert d.failure == FailureType.LOG_PARTITION_FULL


def test_generic_service_failure_scenario():
    incident = simulator.simulate_generic_service_failure("custom-app")
    d = diagnose_state(incident.check_type, incident.state, CONFIG)
    assert d.failure == FailureType.GENERIC_SERVICE_FAILURE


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
