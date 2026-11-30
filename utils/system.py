"""
utils/system.py

Safe, centralized wrappers around Linux system commands.

Design rules (see SECURITY REQUIREMENTS in the project spec):
- Never use shell=True.
- Never build shell strings from user input.
- Every external command is called via subprocess.run([...]) with a fixed
  argument list.
- Every function degrades gracefully (returns a sentinel / None / False)
  instead of raising, so the rest of the application never crashes because
  a command or file is missing.
- Service names passed to systemctl are validated against a strict
  allowlist pattern before use (see is_valid_service_name).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# --------------------------------------------------------------------------
# Low-level command execution
# --------------------------------------------------------------------------

DEFAULT_TIMEOUT = 5  # seconds - keep the UI snappy, never hang forever


@dataclass
class CommandResult:
    ok: bool
    stdout: str = ""
    stderr: str = ""
    returncode: Optional[int] = None
    error: Optional[str] = None  # populated if the command could not even run


def run_command(args: list[str], timeout: int = DEFAULT_TIMEOUT) -> CommandResult:
    """
    Run a command safely and return a CommandResult.
    Never raises. Never uses the shell.
    """
    if not args or not isinstance(args, list):
        return CommandResult(ok=False, error="invalid_arguments")

    executable = shutil.which(args[0])
    if executable is None:
        return CommandResult(ok=False, error=f"command_not_found:{args[0]}")

    try:
        proc = subprocess.run(
            [executable] + args[1:],
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
        )
        return CommandResult(
            ok=proc.returncode == 0,
            stdout=proc.stdout.strip(),
            stderr=proc.stderr.strip(),
            returncode=proc.returncode,
        )
    except subprocess.TimeoutExpired:
        return CommandResult(ok=False, error="timeout")
    except Exception as exc:  # pragma: no cover - defensive catch-all
        return CommandResult(ok=False, error=f"exception:{exc}")


class ProbeError(Exception):
    """A monitoring command could not provide a reading."""


def require_probe(result: CommandResult, *, negative_code: int | None = None) -> None:
    if not result.ok and (result.error or negative_code is None or result.returncode != negative_code):
        raise ProbeError("Timed out" if result.error == "timeout" else "Unavailable")


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


# --------------------------------------------------------------------------
# Service name validation (allowlist-style safety, not a literal allowlist
# of names -- the *configured services list* in config.json is the real
# allowlist. This just prevents injection-style characters from ever
# reaching systemctl).
# --------------------------------------------------------------------------

_SERVICE_NAME_RE = re.compile(r"^[a-zA-Z0-9_.@-]{1,128}$")


def is_valid_service_name(name: str) -> bool:
    if not isinstance(name, str):
        return False
    return bool(_SERVICE_NAME_RE.match(name))


# --------------------------------------------------------------------------
# Host info
# --------------------------------------------------------------------------

def get_hostname() -> str:
    res = run_command(["hostname"])
    if res.ok and res.stdout:
        return res.stdout
    return os.uname().nodename if hasattr(os, "uname") else "unknown-host"


def get_os_pretty_name() -> str:
    os_release = Path("/etc/os-release")
    if os_release.exists():
        try:
            for line in os_release.read_text().splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
        except Exception:
            pass
    return "Unknown Linux"


def get_uptime_seconds() -> Optional[float]:
    proc_uptime = Path("/proc/uptime")
    if proc_uptime.exists():
        try:
            return float(proc_uptime.read_text().split()[0])
        except Exception:
            pass
    return None


def format_uptime(seconds: Optional[float]) -> str:
    if seconds is None:
        return "unknown"
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if not parts:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " ".join(parts)


# --------------------------------------------------------------------------
# CPU
# --------------------------------------------------------------------------

def _read_proc_stat_cpu() -> Optional[tuple]:
    try:
        with open("/proc/stat") as f:
            line = f.readline()
        parts = line.split()
        if parts[0] != "cpu":
            return None
        values = list(map(int, parts[1:]))
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values)
        return idle, total
    except Exception:
        return None


def get_cpu_percent(sample_interval: float = 0.3) -> Optional[float]:
    """
    Compute CPU usage percentage by sampling /proc/stat twice.
    Returns None if unavailable.
    """
    first = _read_proc_stat_cpu()
    if first is None:
        return None
    time.sleep(sample_interval)
    second = _read_proc_stat_cpu()
    if second is None:
        return None

    idle1, total1 = first
    idle2, total2 = second
    total_delta = total2 - total1
    idle_delta = idle2 - idle1

    if total_delta <= 0:
        return None

    usage = (1 - (idle_delta / total_delta)) * 100
    return round(max(0.0, min(100.0, usage)), 1)


@dataclass
class ProcessInfo:
    pid: str
    user: str
    cpu_percent: float
    command: str


def get_top_cpu_processes(limit: int = 5) -> list[ProcessInfo]:
    """
    Uses `ps` (machine-parseable output) rather than `top`, since `top`
    is interactive/screen-oriented and harder to parse reliably.
    """
    res = run_command(["ps", "-eo", "pid,user,pcpu,comm", "--sort=-pcpu"])
    if not res.ok:
        return []

    processes = []
    lines = res.stdout.splitlines()
    for line in lines[1:]:  # skip header
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, user, pcpu, comm = parts
        try:
            cpu_val = float(pcpu)
        except ValueError:
            continue
        processes.append(ProcessInfo(pid=pid, user=user, cpu_percent=cpu_val, command=comm))
        if len(processes) >= limit:
            break
    return processes


# --------------------------------------------------------------------------
# Memory
# --------------------------------------------------------------------------

@dataclass
class MemoryInfo:
    total_kb: int
    available_kb: int
    used_kb: int
    percent_used: float


def get_memory_info() -> Optional[MemoryInfo]:
    meminfo_path = Path("/proc/meminfo")
    if not meminfo_path.exists():
        return None
    try:
        values = {}
        for line in meminfo_path.read_text().splitlines():
            key, _, rest = line.partition(":")
            rest = rest.strip().split()[0]
            values[key] = int(rest)

        total = values.get("MemTotal", 0)
        available = values.get("MemAvailable", values.get("MemFree", 0))
        used = max(0, total - available)
        percent = round((used / total) * 100, 1) if total else 0.0
        return MemoryInfo(total_kb=total, available_kb=available, used_kb=used, percent_used=percent)
    except Exception:
        return None


# --------------------------------------------------------------------------
# Disk
# --------------------------------------------------------------------------

@dataclass
class DiskInfo:
    filesystem: str
    mount: str
    total: str
    used: str
    available: str
    percent_used: int


def get_disk_usage(path: str = "/", *, strict: bool = False) -> Optional[DiskInfo]:
    res = run_command(["df", "-h", "--output=source,size,used,avail,pcent,target", "--", path])
    if strict:
        require_probe(res)
    if not res.ok:
        return None
    lines = res.stdout.splitlines()
    if len(lines) < 2:
        return None
    parts = lines[1].split(None, 5)
    if len(parts) < 6:
        return None
    fs, size, used, avail, pcent, mount = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
    try:
        pcent_val = int(pcent.strip("%"))
    except ValueError:
        return None
    return DiskInfo(filesystem=fs, mount=mount, total=size, used=used, available=avail, percent_used=pcent_val)


def get_large_paths(directory: str, top_n: int = 5) -> list[tuple[str, str]]:
    """
    Return the top_n largest immediate entries under `directory` using `du`.
    Read-only, informational -- never deletes anything.
    """
    if not Path(directory).exists():
        return []
    res = run_command(["du", "-x", "-B1", "--max-depth=1", "--", directory], timeout=10)
    entries = []
    for line in res.stdout.splitlines():
        size, separator, path = line.partition("\t")
        if separator and size.isdigit() and Path(path) != Path(directory):
            entries.append((int(size), path))
    largest = sorted(entries, reverse=True)[:top_n]
    return [(path, _format_byte_size(size)) for size, path in largest]


def _format_byte_size(size: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.3g} {unit}"
        size /= 1024


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------

def get_default_route(*, strict: bool = False) -> Optional[str]:
    res = run_command(["ip", "route", "show", "default"])
    if strict:
        require_probe(res)
    if res.ok and res.stdout:
        return res.stdout.splitlines()[0]
    return None


def get_interfaces_up(*, strict: bool = False) -> list[str]:
    res = run_command(["ip", "-o", "link", "show"])
    if strict:
        require_probe(res)
    if not res.ok:
        return []
    up_interfaces = []
    for line in res.stdout.splitlines():
        if "state UP" in line:
            # format: "2: eth0: <...> ..."
            name = line.split(":", 2)[1].strip().split("@")[0]
            up_interfaces.append(name)
    return up_interfaces


def check_ping(host: str = "8.8.8.8", count: int = 1, timeout: int = 3, *, strict: bool = False) -> bool:
    res = run_command(["ping", "-c", str(count), "-W", str(timeout), host], timeout=timeout + 2)
    if strict:
        require_probe(res, negative_code=1)
    return res.ok


def check_dns(hostname: str = "google.com", *, strict: bool = False) -> bool:
    if strict or command_exists("getent"):
        res = run_command(["getent", "hosts", hostname])
        if strict:
            require_probe(res, negative_code=2)
        return res.ok
    # fallback: python socket resolution
    import socket
    try:
        socket.gethostbyname(hostname)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# systemd services
# --------------------------------------------------------------------------

@dataclass
class ServiceStatus:
    name: str
    installed: bool
    active: bool
    active_state: str = "unknown"     # active / inactive / failed / unknown
    enabled_state: str = "unknown"    # enabled / disabled / static / unknown
    sub_state: str = "unknown"
    error: str | None = None


def get_service_status(name: str) -> ServiceStatus:
    if not is_valid_service_name(name):
        return ServiceStatus(name=name, installed=False, active=False,
                              active_state="invalid_name", error="Unavailable")

    if not command_exists("systemctl"):
        return ServiceStatus(name=name, installed=False, active=False,
                              active_state="systemctl_unavailable", error="Unavailable")

    # `systemctl show` gives machine-readable key=value output -- avoids
    # parsing the human-oriented `systemctl status` text.
    res = run_command([
        "systemctl", "show", "--property=LoadState,ActiveState,SubState,UnitFileState",
        "--no-pager", "--", name,
    ])

    if not res.ok and not res.stdout:
        return ServiceStatus(name=name, installed=False, active=False,
                              active_state="unknown",
                              error="Timed out" if res.error == "timeout" else "Unavailable")

    props = {}
    for line in res.stdout.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            props[k] = v

    load_state = props.get("LoadState")
    active_state = props.get("ActiveState", "unknown")
    sub_state = props.get("SubState", "unknown")
    enabled_state = props.get("UnitFileState", "unknown")

    installed = bool(load_state and load_state != "not-found")
    active = active_state == "active"

    return ServiceStatus(
        name=name,
        installed=installed,
        active=active,
        active_state=active_state,
        enabled_state=enabled_state,
        sub_state=sub_state,
        error="Unavailable" if not load_state or (installed and active_state == "unknown") else None,
    )


def get_service_journal(name: str) -> CommandResult:
    """Read at most 20 recent journal entries for one configured unit."""
    if not is_valid_service_name(name):
        return CommandResult(ok=False, error="invalid_name")
    return run_command(["journalctl", "--no-pager", "--output=short-iso", "-n", "20", f"--unit={name}"])


def restart_service(name: str) -> CommandResult:
    """
    Restart a systemd service. Caller (recovery engine) is responsible for
    confirming this is authorized (allowlisted + user-confirmed) BEFORE
    calling this function. This function itself performs only the
    validity check, not policy/authorization checks.
    """
    if not is_valid_service_name(name):
        return CommandResult(ok=False, error="invalid_service_name")
    if not command_exists("systemctl"):
        return CommandResult(ok=False, error="systemctl_unavailable")

    # Requires appropriate privileges (root or polkit rule). If it fails
    # due to permissions, that is surfaced to the user rather than retried
    # with sudo automatically (least privilege / no silent escalation).
    return run_command(["systemctl", "restart", name], timeout=15)
