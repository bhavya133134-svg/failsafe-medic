"""
monitors/network_monitor.py

Collects real network state, in the shape expected by
core/diagnosis.py.diagnose_network(). Read-only checks:
  ip link / ip route / DNS resolution / ping.
Never modifies network configuration.
"""

from __future__ import annotations

from utils import system as sysutil


def get_network_state(do_internet_check: bool = True) -> dict:
    try:
        interfaces_up = sysutil.get_interfaces_up(strict=True)
        # Ignore loopback-only as "up" for the purpose of this check.
        real_interfaces_up = [i for i in interfaces_up if i != "lo"]
        interface_up = len(real_interfaces_up) > 0

        default_route = sysutil.get_default_route(strict=True)
        has_default_route = bool(default_route)

        dns_ok = sysutil.check_dns(strict=True) if (interface_up and has_default_route) else False

        internet_ok = False
        if do_internet_check and interface_up and has_default_route and dns_ok:
            internet_ok = sysutil.check_ping(strict=True)

    except sysutil.ProbeError as exc:
        return {"available": False, "error": str(exc)}

    return {
        "interface_up": interface_up,
        "interfaces_up": real_interfaces_up,
        "has_default_route": has_default_route,
        "default_route": default_route,
        "dns_ok": dns_ok,
        "internet_ok": internet_ok,
    }
