"""
tests/test_health.py

Covers the new System Health Score feature (core/health.py).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.health import compute_health_score

THRESHOLDS = {
    "cpu_warning": 80, "cpu_critical": 90,
    "memory_warning": 80,
    "disk_warning": 80, "disk_critical": 90,
}


def test_all_healthy_gives_high_score():
    services = [{"installed": True, "active": True}, {"installed": True, "active": True}]
    report = compute_health_score(10.0, 20.0, 30.0, services, THRESHOLDS)
    assert report.status == "HEALTHY"
    assert report.overall_score >= 80


def test_critical_cpu_lowers_score_and_status():
    services = [{"installed": True, "active": True}]
    report = compute_health_score(99.0, 20.0, 30.0, services, THRESHOLDS)
    cpu_component = next(c for c in report.components if c.name == "CPU")
    assert cpu_component.score < 40


def test_failed_service_reduces_services_component():
    services = [
        {"installed": True, "active": False},
        {"installed": True, "active": True},
    ]
    report = compute_health_score(10.0, 10.0, 10.0, services, THRESHOLDS)
    services_component = next(c for c in report.components if c.name == "Services")
    assert services_component.percent_used == 50.0


def test_uninstalled_services_excluded_from_calculation():
    services = [{"installed": False, "active": False}]
    report = compute_health_score(10.0, 10.0, 10.0, services, THRESHOLDS)
    assert all(c.name != "Services" for c in report.components)


def test_missing_memory_and_disk_are_skipped_gracefully():
    report = compute_health_score(10.0, None, None, [], THRESHOLDS)
    names = [c.name for c in report.components]
    assert "Memory" not in names
    assert "Disk" not in names
    assert "CPU" in names


def test_overall_score_bounds():
    services = [{"installed": True, "active": True}]
    report = compute_health_score(100.0, 100.0, 100.0, services, THRESHOLDS)
    assert 0 <= report.overall_score <= 100
    assert report.status == "CRITICAL"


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
