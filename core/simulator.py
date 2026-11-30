"""
core/simulator.py

The Failure Simulator.

CRITICAL SAFETY PROPERTY: this module never modifies the real system. It
only fabricates a SystemState dictionary that *looks like* what a real
monitor would have produced during that failure, and hands it to the same
diagnosis/recovery/verification pipeline used for real monitoring. This
is what lets the demo be safe and repeatable.

Each scenario returns a dict describing:
  - scenario name
  - the synthetic state (same shape as monitors/*.py produce)
  - which diagnosis function in core/diagnosis.py should process it
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Scenario(str, Enum):
    WEB_SERVICE_FAILURE = "Web Service Failure"
    HIGH_CPU_USAGE = "High CPU Usage"
    DISK_NEARLY_FULL = "Disk Nearly Full"
    NETWORK_FAILURE = "Network Failure"
    LOG_PARTITION_FULL = "Log Partition Full"
    GENERIC_SERVICE_FAILURE = "Generic Service Failure"


@dataclass
class SimulatedIncident:
    scenario: Scenario
    check_type: str          # "service" | "cpu" | "disk" | "network"
    state: dict              # matches the shape diagnosis.py functions expect
    description: str         # human-readable, shown to the user


def simulate_web_service_failure(service_name: str = "nginx") -> SimulatedIncident:
    state = {
        "name": service_name,
        "installed": True,
        "active": False,
        "active_state": "failed",
        "sub_state": "failed",
    }
    return SimulatedIncident(
        scenario=Scenario.WEB_SERVICE_FAILURE,
        check_type="service",
        state=state,
        description=f"'{service_name}' is considered unavailable (simulated failed state).",
    )


def simulate_high_cpu(fake_percent: float = 99.0) -> SimulatedIncident:
    top_processes = [
        {"pid": "31337", "user": "www-data", "cpu_percent": 87.4, "command": "stress-worker"},
        {"pid": "9021", "user": "root", "cpu_percent": 6.2, "command": "systemd"},
        {"pid": "512", "user": "mysql", "cpu_percent": 3.1, "command": "mysqld"},
    ]
    state = {"cpu_percent": fake_percent, "top_processes": top_processes}
    return SimulatedIncident(
        scenario=Scenario.HIGH_CPU_USAGE,
        check_type="cpu",
        state=state,
        description=f"CPU usage simulated at {fake_percent}%.",
    )


def simulate_disk_nearly_full(fake_percent: int = 93, mount: str = "/") -> SimulatedIncident:
    large_paths = [
        ("/var/log", "1.8G"),
        ("/var/cache", "740M"),
        ("/home/user/downloads", "512M"),
    ]
    state = {"percent_used": fake_percent, "mount": mount, "large_paths": large_paths}
    return SimulatedIncident(
        scenario=Scenario.DISK_NEARLY_FULL,
        check_type="disk",
        state=state,
        description=f"Disk usage on '{mount}' simulated at {fake_percent}%.",
    )


def simulate_network_failure(mode: str = "no_route") -> SimulatedIncident:
    """
    mode: one of "interface_down", "no_route", "dns_failure", "unreachable"
    Lets the demo show that the diagnosis engine distinguishes between
    different network failure causes, as required by the spec.
    """
    presets = {
        "interface_down": {"interface_up": False, "has_default_route": False,
                            "dns_ok": False, "internet_ok": False},
        "no_route": {"interface_up": True, "has_default_route": False,
                     "dns_ok": False, "internet_ok": False},
        "dns_failure": {"interface_up": True, "has_default_route": True,
                         "dns_ok": False, "internet_ok": False},
        "unreachable": {"interface_up": True, "has_default_route": True,
                         "dns_ok": True, "internet_ok": False},
    }
    state = presets.get(mode, presets["no_route"])
    return SimulatedIncident(
        scenario=Scenario.NETWORK_FAILURE,
        check_type="network",
        state=state,
        description=f"Network failure simulated (mode={mode}).",
    )


def simulate_log_partition_full(fake_percent: int = 95, mount: str = "/var/log") -> SimulatedIncident:
    large_paths = [
        ("syslog", "620M"),
        ("nginx/access.log", "410M"),
        ("journal", "300M"),
    ]
    state = {"percent_used": fake_percent, "mount": mount, "large_paths": large_paths}
    return SimulatedIncident(
        scenario=Scenario.LOG_PARTITION_FULL,
        check_type="disk",
        state=state,
        description=f"Log partition '{mount}' simulated at {fake_percent}%.",
    )


def simulate_generic_service_failure(service_name: str) -> SimulatedIncident:
    state = {
        "name": service_name,
        "installed": True,
        "active": False,
        "active_state": "inactive",
        "sub_state": "dead",
    }
    return SimulatedIncident(
        scenario=Scenario.GENERIC_SERVICE_FAILURE,
        check_type="service",
        state=state,
        description=f"'{service_name}' is considered stopped (simulated inactive state).",
    )


SCENARIO_MENU = [
    (Scenario.WEB_SERVICE_FAILURE, "Web Service Failure"),
    (Scenario.HIGH_CPU_USAGE, "High CPU Usage"),
    (Scenario.DISK_NEARLY_FULL, "Disk Nearly Full"),
    (Scenario.NETWORK_FAILURE, "Network Failure"),
    (Scenario.LOG_PARTITION_FULL, "Log Partition Full"),
    (Scenario.GENERIC_SERVICE_FAILURE, "Generic Service Failure"),
]
