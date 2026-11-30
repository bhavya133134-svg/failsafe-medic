"""
tests/test_diagnosis.py

Covers Test 1 (healthy system) and parts of Test 2-5 (diagnosis stage)
from docs/test-plan.md.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import diagnosis as diag


def test_healthy_service_reports_none():
    state = {"name": "nginx", "installed": True, "active": True,
             "active_state": "active", "sub_state": "running"}
    d = diag.diagnose_service(state)
    assert d.failure == diag.FailureType.NONE
    assert d.severity == diag.Severity.NONE


def test_service_down_reports_service_down():
    state = {"name": "nginx", "installed": True, "active": False,
             "active_state": "failed", "sub_state": "failed"}
    d = diag.diagnose_service(state)
    assert d.failure == diag.FailureType.SERVICE_DOWN
    assert d.severity == diag.Severity.HIGH
    assert d.recommended_action == diag.RecommendedAction.RESTART_SERVICE


def test_missing_service_does_not_crash():
    state = {"name": "not-a-real-service", "installed": False, "active": False}
    d = diag.diagnose_service(state)
    assert d.failure == diag.FailureType.NONE
    assert "not installed" in d.evidence[0]


def test_high_cpu_critical():
    thresholds = {"cpu_warning": 80, "cpu_critical": 90}
    d = diag.diagnose_cpu(99.0, thresholds, top_processes=[
        {"pid": "1", "user": "root", "cpu_percent": 90.0, "command": "stress"}
    ])
    assert d.failure == diag.FailureType.HIGH_CPU
    assert d.severity == diag.Severity.CRITICAL


def test_cpu_normal():
    thresholds = {"cpu_warning": 80, "cpu_critical": 90}
    d = diag.diagnose_cpu(10.0, thresholds)
    assert d.failure == diag.FailureType.NONE


def test_disk_critical():
    thresholds = {"disk_warning": 80, "disk_critical": 90}
    d = diag.diagnose_disk(93, thresholds, mount="/")
    assert d.failure == diag.FailureType.DISK_CRITICAL
    assert d.severity == diag.Severity.CRITICAL


def test_log_partition_full_detected_separately_from_generic_disk():
    thresholds = {"disk_warning": 80, "disk_critical": 90}
    d = diag.diagnose_disk(95, thresholds, mount="/var/log")
    assert d.failure == diag.FailureType.LOG_PARTITION_FULL
    assert d.recommended_action == diag.RecommendedAction.SUGGEST_LOG_ROTATION


def test_network_interface_down():
    state = {"interface_up": False, "has_default_route": False, "dns_ok": False, "internet_ok": False}
    d = diag.diagnose_network(state)
    assert d.failure == diag.FailureType.NETWORK_INTERFACE_DOWN
    assert d.severity == diag.Severity.CRITICAL


def test_network_no_route_distinct_from_interface_down():
    state = {"interface_up": True, "has_default_route": False, "dns_ok": False, "internet_ok": False}
    d = diag.diagnose_network(state)
    assert d.failure == diag.FailureType.NETWORK_NO_ROUTE


def test_network_dns_failure_distinct():
    state = {"interface_up": True, "has_default_route": True, "dns_ok": False, "internet_ok": False}
    d = diag.diagnose_network(state)
    assert d.failure == diag.FailureType.NETWORK_DNS_FAILURE


def test_network_healthy():
    state = {"interface_up": True, "has_default_route": True, "dns_ok": True, "internet_ok": True}
    d = diag.diagnose_network(state)
    assert d.failure == diag.FailureType.NONE


if __name__ == "__main__":
    import inspect
    failures = 0
    tests = [obj for name, obj in list(globals().items()) if name.startswith("test_")]
    for t in tests:
        try:
            t()
            print(f"PASS: {t.__name__}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL: {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    sys.exit(1 if failures else 0)
