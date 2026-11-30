"""
core/diagnosis.py

The Diagnosis Engine.

Input:  a SystemState (produced either by real monitors/ or by the
        simulator core/simulator.py -- both produce the exact same shape
        of data, which is the key architectural requirement of this
        project: simulated and real failures flow through one pipeline).

Output: a Diagnosis object:
        failure type, severity, evidence, recommended action.

This module contains NO subprocess calls and performs NO system changes.
It is a pure decision-making layer over structured data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class FailureType(str, Enum):
    NONE = "NONE"
    SERVICE_DOWN = "SERVICE_DOWN"
    HIGH_CPU = "HIGH_CPU"
    HIGH_MEMORY = "HIGH_MEMORY"
    DISK_CRITICAL = "DISK_CRITICAL"
    DISK_WARNING = "DISK_WARNING"
    NETWORK_INTERFACE_DOWN = "NETWORK_INTERFACE_DOWN"
    NETWORK_NO_ROUTE = "NETWORK_NO_ROUTE"
    NETWORK_DNS_FAILURE = "NETWORK_DNS_FAILURE"
    NETWORK_UNREACHABLE = "NETWORK_UNREACHABLE"
    LOG_PARTITION_FULL = "LOG_PARTITION_FULL"
    GENERIC_SERVICE_FAILURE = "GENERIC_SERVICE_FAILURE"
    UNKNOWN = "UNKNOWN"


class Severity(str, Enum):
    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RecommendedAction(str, Enum):
    NONE = "none"
    RESTART_SERVICE = "restart_service"
    INVESTIGATE_PROCESS = "investigate_process"
    ALERT_ADMIN = "alert_admin"
    SUGGEST_DISK_CLEANUP = "suggest_disk_cleanup"
    SUGGEST_LOG_ROTATION = "suggest_log_rotation"
    CHECK_NETWORK_CONFIG = "check_network_config"
    MANUAL_REVIEW = "manual_review"


@dataclass
class Diagnosis:
    failure: FailureType
    severity: Severity
    evidence: list[str] = field(default_factory=list)
    recommended_action: RecommendedAction = RecommendedAction.NONE
    context: dict = field(default_factory=dict)  # e.g. {"service": "nginx"}

    def to_dict(self) -> dict:
        return {
            "failure": self.failure.value,
            "severity": self.severity.value,
            "evidence": list(self.evidence),
            "recommended_action": self.recommended_action.value,
            "context": dict(self.context),
        }


# --------------------------------------------------------------------------
# Diagnosis rules
#
# Each function takes the relevant piece of SystemState and returns a
# Diagnosis. core/monitor.py calls the appropriate one(s) depending on
# what changed / what scenario is active.
# --------------------------------------------------------------------------

def diagnose_service(service_state: dict) -> Diagnosis:
    """
    service_state example:
        {"name": "nginx", "installed": True, "active": False,
         "active_state": "failed", "sub_state": "failed"}
    """
    name = service_state.get("name", "unknown")

    if not service_state.get("installed", False):
        return Diagnosis(
            failure=FailureType.NONE,
            severity=Severity.NONE,
            evidence=[f"Service '{name}' is not installed on this system."],
            recommended_action=RecommendedAction.NONE,
            context={"service": name},
        )

    if service_state.get("active", False):
        return Diagnosis(
            failure=FailureType.NONE,
            severity=Severity.NONE,
            evidence=[f"Service '{name}' is active."],
            recommended_action=RecommendedAction.NONE,
            context={"service": name},
        )

    active_state = service_state.get("active_state", "unknown")
    evidence = [f"systemctl reports ActiveState={active_state} for '{name}'."]
    if service_state.get("sub_state"):
        evidence.append(f"SubState={service_state['sub_state']}.")

    failure_type = (
        FailureType.SERVICE_DOWN if name in ("nginx", "apache2", "httpd")
        else FailureType.GENERIC_SERVICE_FAILURE
    )

    return Diagnosis(
        failure=failure_type,
        severity=Severity.HIGH,
        evidence=evidence,
        recommended_action=RecommendedAction.RESTART_SERVICE,
        context={"service": name},
    )


def diagnose_cpu(cpu_percent: float, thresholds: dict, top_processes: list | None = None) -> Diagnosis:
    warning = thresholds.get("cpu_warning", 80)
    critical = thresholds.get("cpu_critical", 90)

    evidence = [f"CPU usage measured at {cpu_percent}%."]
    if top_processes:
        evidence.append("Top processes by CPU:")
        for process in top_processes[:5]:
            evidence.append(
                f"PID {process.get('pid')} · {process.get('command')} · "
                f"{process.get('user')} · {process.get('cpu_percent')}% CPU"
            )
    else:
        evidence.append("Top processes unavailable.")

    if cpu_percent >= critical:
        return Diagnosis(
            failure=FailureType.HIGH_CPU,
            severity=Severity.CRITICAL,
            evidence=evidence,
            recommended_action=RecommendedAction.INVESTIGATE_PROCESS,
            context={"cpu_percent": cpu_percent},
        )
    if cpu_percent >= warning:
        return Diagnosis(
            failure=FailureType.HIGH_CPU,
            severity=Severity.MEDIUM,
            evidence=evidence,
            recommended_action=RecommendedAction.INVESTIGATE_PROCESS,
            context={"cpu_percent": cpu_percent},
        )
    return Diagnosis(
        failure=FailureType.NONE,
        severity=Severity.NONE,
        evidence=[f"CPU usage normal at {cpu_percent}%."],
        recommended_action=RecommendedAction.NONE,
        context={"cpu_percent": cpu_percent},
    )


def diagnose_disk(percent_used: int, thresholds: dict, mount: str = "/",
                   large_paths: list | None = None) -> Diagnosis:
    warning = thresholds.get("disk_warning", 80)
    critical = thresholds.get("disk_critical", 90)

    evidence = [f"Disk usage on '{mount}' at {percent_used}%."]
    if large_paths:
        evidence.append("Largest directories measured on this filesystem:")
        evidence.extend(f"{path} ({size})" for path, size in large_paths[:5])
    else:
        evidence.append("Largest directories unavailable.")

    if percent_used >= critical:
        failure = (FailureType.LOG_PARTITION_FULL if mount.rstrip("/").endswith("log")
                   else FailureType.DISK_CRITICAL)
        return Diagnosis(
            failure=failure,
            severity=Severity.CRITICAL,
            evidence=evidence,
            recommended_action=(
                RecommendedAction.SUGGEST_LOG_ROTATION if failure == FailureType.LOG_PARTITION_FULL
                else RecommendedAction.SUGGEST_DISK_CLEANUP
            ),
            context={"mount": mount, "percent_used": percent_used},
        )
    if percent_used >= warning:
        return Diagnosis(
            failure=FailureType.DISK_WARNING,
            severity=Severity.MEDIUM,
            evidence=evidence,
            recommended_action=RecommendedAction.SUGGEST_DISK_CLEANUP,
            context={"mount": mount, "percent_used": percent_used},
        )
    return Diagnosis(
        failure=FailureType.NONE,
        severity=Severity.NONE,
        evidence=[f"Disk usage on '{mount}' normal at {percent_used}%."],
        recommended_action=RecommendedAction.NONE,
        context={"mount": mount, "percent_used": percent_used},
    )


def diagnose_network(network_state: dict) -> Diagnosis:
    """
    network_state example:
        {"interface_up": True, "has_default_route": True,
         "dns_ok": True, "internet_ok": False}
    """
    evidence = []

    if not network_state.get("interface_up", True):
        evidence.append("No network interface reported as UP.")
        return Diagnosis(
            failure=FailureType.NETWORK_INTERFACE_DOWN,
            severity=Severity.CRITICAL,
            evidence=evidence,
            recommended_action=RecommendedAction.CHECK_NETWORK_CONFIG,
        )

    if not network_state.get("has_default_route", True):
        evidence.append("No default route configured.")
        return Diagnosis(
            failure=FailureType.NETWORK_NO_ROUTE,
            severity=Severity.HIGH,
            evidence=evidence,
            recommended_action=RecommendedAction.CHECK_NETWORK_CONFIG,
        )

    if not network_state.get("dns_ok", True):
        evidence.append("DNS resolution failed.")
        return Diagnosis(
            failure=FailureType.NETWORK_DNS_FAILURE,
            severity=Severity.HIGH,
            evidence=evidence,
            recommended_action=RecommendedAction.CHECK_NETWORK_CONFIG,
        )

    if not network_state.get("internet_ok", True):
        evidence.append("Interface up, route present, DNS ok, but external connectivity failed (ping).")
        return Diagnosis(
            failure=FailureType.NETWORK_UNREACHABLE,
            severity=Severity.MEDIUM,
            evidence=evidence,
            recommended_action=RecommendedAction.ALERT_ADMIN,
        )

    return Diagnosis(
        failure=FailureType.NONE,
        severity=Severity.NONE,
        evidence=["Network interface up, route present, DNS ok, internet reachable."],
        recommended_action=RecommendedAction.NONE,
    )


# --------------------------------------------------------------------------
# Display helpers (used by main.py / core/report.py).
#
# These do NOT change the underlying Severity enum (tests and internal
# logic still use NONE/LOW/MEDIUM/HIGH/CRITICAL) -- they only affect how a
# "nothing wrong" result is *labeled* for a human reader, since "NONE" is
# accurate internally but "INFO" reads better on a report/dashboard.
# --------------------------------------------------------------------------

def severity_label(severity: Severity) -> str:
    """Human-facing label for a severity level."""
    if severity == Severity.NONE:
        return "INFO"
    return severity.value


ROOT_CAUSE_TEXT: dict[FailureType, str] = {
    FailureType.NONE: "No fault present.",
    FailureType.SERVICE_DOWN: "The web service process is not running or has crashed.",
    FailureType.HIGH_CPU: "One or more processes are consuming an unusually high share of CPU.",
    FailureType.HIGH_MEMORY: "System memory is close to exhaustion.",
    FailureType.DISK_CRITICAL: "A filesystem has filled up, most likely due to accumulated data, logs, or caches.",
    FailureType.DISK_WARNING: "A filesystem is approaching capacity and should be reviewed soon.",
    FailureType.NETWORK_INTERFACE_DOWN: "The network interface itself is down (cable/driver/link issue).",
    FailureType.NETWORK_NO_ROUTE: "The interface is up but no default route is configured, so traffic cannot leave the host.",
    FailureType.NETWORK_DNS_FAILURE: "Routing works but DNS resolution is failing, so hostnames cannot be resolved.",
    FailureType.NETWORK_UNREACHABLE: "Routing and DNS are fine, but the external network/internet is not reachable.",
    FailureType.LOG_PARTITION_FULL: "The log storage location has filled up, usually due to unrotated or oversized logs.",
    FailureType.GENERIC_SERVICE_FAILURE: "A configured service has stopped or failed to start.",
    FailureType.UNKNOWN: "The check type was not recognized by the diagnosis engine.",
}


def root_cause_text(diagnosis: "Diagnosis") -> str:
    return ROOT_CAUSE_TEXT.get(diagnosis.failure, "Root cause could not be determined automatically.")
