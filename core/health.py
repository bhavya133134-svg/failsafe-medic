"""
core/health.py

Computes a single overall System Health Score (0-100) from CPU, memory,
disk, and service-availability data, plus a per-component breakdown
suitable for a bar-chart style display.

Pure function, no I/O -- takes already-collected state and returns a
structured result. Read-only / display-only; does not affect diagnosis
or recovery decisions (those are driven by core/diagnosis.py thresholds
independently).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ComponentScore:
    name: str
    percent_used: float   # 0-100, "how full/loaded" (higher = worse), except services
    score: int            # 0-100, "how healthy" (higher = better)


@dataclass
class HealthReport:
    components: list[ComponentScore] = field(default_factory=list)
    overall_score: int = 100
    status: str = "HEALTHY"   # HEALTHY | WARNING | CRITICAL

    def to_dict(self) -> dict:
        return {
            "components": [
                {"name": c.name, "percent_used": c.percent_used, "score": c.score}
                for c in self.components
            ],
            "overall_score": self.overall_score,
            "status": self.status,
        }


def _usage_to_score(percent_used: float, warning: float, critical: float) -> int:
    """
    Converts a 'percent used' style metric (higher = worse) into a 0-100
    health score (higher = better), anchored at the configured thresholds
    rather than a fixed curve, so the score reflects the same thresholds
    the diagnosis engine uses.
    """
    percent_used = max(0.0, min(100.0, percent_used))
    if percent_used >= critical:
        # Above critical: score drops toward 0 as it approaches 100% used.
        remaining = max(0.0, 100.0 - percent_used)
        return int(round((remaining / max(1.0, 100.0 - critical)) * 30))
    if percent_used >= warning:
        # Between warning and critical: score drops from ~70 to ~30.
        span = max(1.0, critical - warning)
        progress = (percent_used - warning) / span
        return int(round(70 - progress * 40))
    # Below warning: score drops gently from 100 to ~70.
    span = max(1.0, warning)
    progress = percent_used / span
    return int(round(100 - progress * 30))


def compute_health_score(
    cpu_percent: float,
    memory_percent: float | None,
    disk_percent: float | None,
    service_states: list[dict],
    thresholds: dict,
) -> HealthReport:
    components: list[ComponentScore] = []

    cpu_score = _usage_to_score(
        cpu_percent, thresholds.get("cpu_warning", 80), thresholds.get("cpu_critical", 90)
    )
    components.append(ComponentScore(name="CPU", percent_used=cpu_percent, score=cpu_score))

    if memory_percent is not None:
        mem_score = _usage_to_score(
            memory_percent, thresholds.get("memory_warning", 80), thresholds.get("memory_warning", 80) + 10
        )
        components.append(ComponentScore(name="Memory", percent_used=memory_percent, score=mem_score))

    if disk_percent is not None:
        disk_score = _usage_to_score(
            disk_percent, thresholds.get("disk_warning", 80), thresholds.get("disk_critical", 90)
        )
        components.append(ComponentScore(name="Disk", percent_used=disk_percent, score=disk_score))

    installed_services = [s for s in service_states if s.get("installed")]
    if installed_services:
        active_count = sum(1 for s in installed_services if s.get("active"))
        service_percent = round((active_count / len(installed_services)) * 100, 1)
        # For services, "percent_used" is repurposed as "percent healthy" for
        # display purposes (100% active = fully healthy), so the score is
        # simply that percentage rather than an inverted usage curve.
        components.append(ComponentScore(name="Services", percent_used=service_percent,
                                          score=int(round(service_percent))))

    if not components:
        return HealthReport(components=[], overall_score=100, status="HEALTHY")

    overall = int(round(sum(c.score for c in components) / len(components)))

    if overall < 50:
        status = "CRITICAL"
    elif overall < 80:
        status = "WARNING"
    else:
        status = "HEALTHY"

    return HealthReport(components=components, overall_score=overall, status=status)
