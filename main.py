#!/usr/bin/env python3
"""
main.py

FailSafe Medic - "What If This Service Dies?"
Linux Fault Simulation, Detection & Automatic Recovery System.

Interactive menu (required) + optional CLI flags:
    python3 main.py
    python3 main.py --monitor
    python3 main.py --simulate service_failure
    python3 main.py --diagnose
    python3 main.py --report <incident_id>
    python3 main.py --dry-run
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable
from select import select

from core import simulator
from core.health import compute_health_score
from core.monitor import run_incident_pipeline
from core.recovery import RunMode
from core.report import build_text_report, save_report
from monitors import cpu_monitor, disk_monitor, memory_monitor, network_monitor, service_monitor
from utils import formatting as fmt
from utils import system as sysutil
from utils.config import DEFAULT_CONFIG, load_config
from utils.logger import INCIDENT_ID, list_incidents, now_iso


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------

def confirm(prompt: str) -> bool:
    """Interactive confirmation. Default answer is No (fail-safe)."""
    try:
        answer = input(f"\n{fmt.C.YELLOW}\u26a0 REAL ACTION{fmt.C.RESET}\n\n{prompt}\nContinue? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer == "y"


def pause():
    try:
        input("\nPress Enter to continue...")
    except EOFError:
        pass


def system_health(cpu_state, mem_state, disk_state, config):
    thresholds = config.get("thresholds", {})
    health = compute_health_score(
        cpu_percent=cpu_state.get("cpu_percent", 0),
        memory_percent=mem_state.get("percent_used") if mem_state.get("available") else None,
        disk_percent=disk_state.get("percent_used") if disk_state.get("available") else None,
        service_states=[],
        thresholds=thresholds,
    )
    # Keep a CPU or disk alert visible even when the average score is high.
    if "cpu_percent" not in cpu_state:
        health.components = [component for component in health.components if component.name != "CPU"]
        health.status = "UNKNOWN"
        return health

    cpu = cpu_state["cpu_percent"]
    disk = disk_state.get("percent_used", 0)
    if cpu >= thresholds.get("cpu_critical", 90) or disk >= thresholds.get("disk_critical", 90):
        health.status = "CRITICAL"
    elif health.status == "HEALTHY" and (
        cpu >= thresholds.get("cpu_warning", 80) or disk >= thresholds.get("disk_warning", 80)
    ):
        health.status = "WARNING"
    return health


def network_status(state):
    if state.get("available") is False:
        return state.get("error") or "Unavailable"
    if state.get("internet_ok"):
        return "ONLINE"
    return "DEGRADED" if state.get("interface_up") else "OFFLINE"


# --------------------------------------------------------------------------
# Menu 1: Live System Monitor
# --------------------------------------------------------------------------

def run_monitor(config: dict, render: Callable[[dict], None], *, journal: bool = False) -> None:
    default_interval = DEFAULT_CONFIG["monitoring_interval"]
    interval = config.get("monitoring_interval", default_interval)
    if type(interval) is not int or interval < 1:
        interval = default_interval

    interactive = sys.stdin.isatty()
    redraw = interactive and sys.stdout.isatty()
    while True:
        try:
            render(config)
            print(f"\nLast updated: {now_iso()}")
            journal_hint = "  [j SERVICE] Recent journal" if journal else ""
            print(f"Auto-refresh every {interval}s  [r] Refresh now{journal_hint}  [0] Back: ",
                  end="", flush=True)
            if not interactive or select([sys.stdin], [], [], interval)[0]:
                choice = input().strip()
                if choice in ("0", ""):
                    return
                command, _, argument = choice.partition(" ")
                if journal and command.lower() == "j":
                    show_service_journal(argument.strip(), config)
                    pause()
            if redraw:
                print("\033[H\033[2J", end="")
            else:
                print()
        except (EOFError, KeyboardInterrupt):
            print()
            return


def show_live_monitor(config: dict):
    run_monitor(config, _print_system_status)


def _print_system_status(config: dict):
    print(fmt.header("SYSTEM STATUS", 50))
    print()
    hostname = sysutil.get_hostname()
    os_name = sysutil.get_os_pretty_name()
    uptime = sysutil.format_uptime(sysutil.get_uptime_seconds())

    cpu_state = cpu_monitor.get_cpu_state(top_n=0)
    mem_state = memory_monitor.get_memory_state()
    disk_state = disk_monitor.get_disk_state("/")
    net_state = network_monitor.get_network_state(do_internet_check=True)
    health = system_health(cpu_state, mem_state, disk_state, config)

    print(fmt.kv_line("Hostname", hostname))
    print(fmt.kv_line("OS", os_name))
    print(fmt.kv_line("Uptime", uptime))
    print()
    usage = {component.name: fmt.bar(component.percent_used) for component in health.components}
    for name, state in (("CPU", cpu_state), ("Memory", mem_state), ("Disk", disk_state)):
        print(fmt.kv_line(f"{name} Usage", usage.get(name, state.get("error") or "Unavailable")))
    network = network_status(net_state)
    print(fmt.kv_line("Network", network if net_state.get("available") is False else fmt.status_word(network)))
    print()
    if not {"CPU", "Memory", "Disk"} <= usage.keys():
        print(fmt.kv_line("Health Score", "Unavailable"))
    else:
        print(fmt.kv_line("Health Score", f"{health.overall_score}/100"))
        print(fmt.kv_line("System Health", fmt.status_word(health.status)))


# --------------------------------------------------------------------------
# Menu 2: Service Monitor
# --------------------------------------------------------------------------

def show_service_monitor(config: dict):
    run_monitor(config, _print_service_status, journal=True)


def _print_service_status(config: dict):
    print(fmt.header("SERVICE MONITOR", 50))
    services = config.get("services", [])
    if not services:
        print("\nNo services configured. Edit config/config.json to add some.")
        return

    for name in services:
        status = sysutil.get_service_status(name)
        print()
        print(fmt.section(name))
        if status.error:
            print(f"  Status    : {status.error}")
            continue
        if not status.installed:
            print("  Installed : NO (service unit not found on this system)")
            continue
        print("  Installed : YES")
        active_label = "RUNNING" if status.active else status.active_state.upper()
        print(f"  Active    : {fmt.status_word(active_label)}")
        print(f"  Enabled   : {status.enabled_state}")
        print(f"  SubState  : {status.sub_state}")


def show_service_journal(service: str, config: dict) -> None:
    if service not in config.get("services", []):
        print("Enter j followed by a configured service name, for example j ssh.")
        return
    result = sysutil.get_service_journal(service)
    print(fmt.section(f"RECENT JOURNAL ({service})"))
    if result.error == "timeout":
        print("Timed out")
    elif not result.ok:
        print("Journal unavailable. Check that journalctl is installed and you can read this unit's journal.")
    else:
        lines = ("".join(character for character in line if character.isprintable() or character == "\t")
                 for line in result.stdout.splitlines())
        print("\n".join(lines) or "No entries visible for this service.")


# --------------------------------------------------------------------------
# Menu 3: Failure Simulator
# --------------------------------------------------------------------------

SIMULATOR_BUILDERS = {
    "1": lambda config: simulator.simulate_web_service_failure(
        _pick_web_service(config) or "nginx"
    ),
    "2": lambda config: simulator.simulate_high_cpu(),
    "3": lambda config: simulator.simulate_disk_nearly_full(),
    "4": lambda config: simulator.simulate_network_failure("no_route"),
    "5": lambda config: simulator.simulate_log_partition_full(),
    "6": lambda config: simulator.simulate_generic_service_failure(
        _pick_any_service(config) or "example-service"
    ),
}


def _pick_web_service(config):
    for candidate in ("nginx", "apache2", "httpd"):
        if candidate in config.get("services", []):
            return candidate
    return config.get("services", ["nginx"])[0] if config.get("services") else "nginx"


def _pick_any_service(config):
    services = config.get("services", [])
    return services[0] if services else None


def run_failure_simulator(config: dict, mode_override: RunMode | None = None):
    print(fmt.header("FAILURE SIMULATOR", 50))
    print()
    labels = {
        "1": "Web Service Failure",
        "2": "High CPU Usage",
        "3": "Disk Nearly Full",
        "4": "Network Failure",
        "5": "Log Partition Full",
        "6": "Generic Service Failure",
    }
    for key, label in labels.items():
        print(f"{key}. {label}")
    print("0. Back")

    choice = input("\nChoose scenario: ").strip()
    if choice == "0" or choice not in SIMULATOR_BUILDERS:
        return

    incident = SIMULATOR_BUILDERS[choice](config)

    print()
    print(fmt.section("SIMULATION EVENT"))
    print(f"\nScenario:\n{incident.scenario.value}")
    print(f"\nSimulated condition:\n{incident.description}")

    mode = mode_override or RunMode.SIMULATION
    result = run_incident_pipeline(
        scenario_name=incident.scenario.value,
        check_type=incident.check_type,
        state=incident.state,
        config=config,
        mode=mode,
        detection_source="Failure Simulator",
        confirm_callback=confirm,
        execute=True,
    )
    _print_pipeline_result(result)
    pause()


# --------------------------------------------------------------------------
# Menu 4: Diagnose System (real, diagnosis only, no recovery execution)
# --------------------------------------------------------------------------

def run_diagnose_system(config: dict):
    print(fmt.header("DIAGNOSE SYSTEM (LIVE, READ-ONLY)", 50))
    print("\nChecking CPU, disk and network...\n")

    results = []

    cpu_state = cpu_monitor.get_cpu_state()
    results.append(("cpu", cpu_state, "CPU Check"))

    disk_state = disk_monitor.get_disk_state("/")
    if disk_state.get("available") and disk_state["percent_used"] >= config.get("thresholds", {}).get("disk_warning", 80):
        disk_state["large_paths"] = sysutil.get_large_paths(disk_state.get("mount", "/"))
    results.append(("disk", disk_state, "Disk Check (/)"))

    net_state = network_monitor.get_network_state()
    results.append(("network", net_state, "Network Check"))

    any_issue = False
    incomplete = False
    for check_type, state, source in results:
        if state.get("available") is False or state.get("error"):
            incomplete = True
            print(fmt.kv_line(source, state.get("error") or "Unavailable"))
            continue
        pipeline_result = run_incident_pipeline(
            scenario_name=source,
            check_type=check_type,
            state=state,
            config=config,
            mode=RunMode.DRY_RUN,
            detection_source="Diagnose System (menu)",
            execute=False,
        )
        d = pipeline_result.diagnosis
        if d.failure.value != "NONE":
            any_issue = True
            print(fmt.section(source))
            print(f"  Failure   : {d.failure.value}")
            print(f"  Severity  : {fmt.status_word(d.severity.value)}")
            for e in d.evidence:
                print(f"  - {e}")
            print(f"  Suggested : {pipeline_result.recovery_plan.action}")
            if pipeline_result.incident_id:
                print(f"  Incident  : {pipeline_result.incident_id}")
            print()
        elif pipeline_result.incident_id:
            print(f"{pipeline_result.incident_id} · Recovered ({source})")

    if not any_issue and not incomplete:
        print(fmt.status_word("HEALTHY") + "  No issues detected on this system.\n")

    pause()


# --------------------------------------------------------------------------
# Menu 5: Recovery Center (live mode, executes with confirmation)
# --------------------------------------------------------------------------

def run_recovery_center(config: dict):
    print(fmt.header("RECOVERY CENTER (LIVE)", 50))
    print(fmt.alert(
        "LIVE mode may modify the running system. Every disruptive action requires confirmation.",
        level="WARNING",
    ))
    services = config.get("services", [])
    if not services:
        print("\nNo services configured.")
        pause()
        return

    print("\nConfigured services:")
    for i, name in enumerate(services, start=1):
        print(f"{i}. {name}")
    print("0. Back")

    choice = input("\nSelect a service to check/recover: ").strip()
    if choice == "0" or not choice.isdigit():
        return
    idx = int(choice) - 1
    if idx < 0 or idx >= len(services):
        print("Invalid selection.")
        pause()
        return

    service_name = services[idx]
    state = service_monitor.get_service_state(service_name)
    if state.get("error"):
        print(f"{service_name}: {state['error']}")
        pause()
        return

    result = run_incident_pipeline(
        scenario_name=f"Live Recovery Check ({service_name})",
        check_type="service",
        state=state,
        config=config,
        mode=RunMode.LIVE,
        detection_source="Recovery Center",
        confirm_callback=confirm,
        execute=True,
    )
    _print_pipeline_result(result)
    pause()


# --------------------------------------------------------------------------
# Menu 6: Incident History
# --------------------------------------------------------------------------

def resolve_incident(selection: str, incidents: list[dict], visible: list[dict] | None = None) -> dict | None:
    """Find a displayed row or an ID in the current incident list."""
    row_match = re.fullmatch(r"#([0-9]{1,2})", selection)
    if row_match and visible:
        row = int(row_match[1])
        if 1 <= row <= len(visible):
            return visible[row - 1]

    requested = INCIDENT_ID.fullmatch(selection) or re.fullmatch(r"(?:([0-9]{4})-)?([0-9]+)", selection)
    if requested:
        year, sequence = requested.groups()
        matches = []
        for incident in incidents:
            match = INCIDENT_ID.fullmatch(incident["incident_id"])
            if match and (year is None or year == match[1]) and (
                sequence.lstrip("0") == match[2].lstrip("0")
            ):
                matches.append(incident)
        if len(matches) == 1:
            return matches[0]
        if matches:
            print("Several incidents match. Enter a year and number:")
            for incident in matches:
                print(f"  {incident['incident_id'][4:]}  {incident.get('scenario', '')}")
            return None

    print("Incident not found. Check the row number or ID.")
    return None


def parse_incident_filters(query: str) -> dict[str, str]:
    filters = {}
    keywords = []
    for term in query.lower().split():
        if "=" not in term:
            keywords.append(term)
            continue
        key, _, value = term.partition("=")
        if key not in ("service", "type", "severity", "state") or not value:
            raise ValueError(f"Invalid filter '{term}'. Use service=, type=, severity=, or state=.")
        if key == "state" and value not in ("open", "closed", "untracked"):
            raise ValueError("State must be open, closed, or untracked.")
        filters[key] = value
    if keywords:
        filters["text"] = " ".join(keywords)
    return filters


def filter_incidents(incidents: list[dict], filters: dict[str, str]) -> list[dict]:
    filters = {key: value.removesuffix(".service") if key == "service" else value
               for key, value in filters.items()}
    keywords = filters.pop("text", "").replace("_", " ").split()

    def matches(incident):
        context = (incident.get("diagnosis") or {}).get("context") or {}
        state = incident.get("system_state") or {}
        service = context.get("service") or state.get("name") or ""
        fields = {
            "service": str(service).lower().removesuffix(".service"),
            "type": incident.get("incident_type") or "",
            "severity": incident.get("severity_label") or incident.get("severity") or "",
            "state": incident.get("lifecycle") or "untracked",
        }
        searchable = " ".join(str(value) for value in (
            *fields.values(), incident.get("scenario", ""), fmt.incident_recovery_label(incident),
        )).lower().replace("_", " ")
        return (all(str(fields[key]).lower() == value for key, value in filters.items())
                and all(word in searchable for word in keywords))

    return [incident for incident in incidents if matches(incident)]


def choose_incident(*, report: bool = False) -> dict | None:
    title = "GENERATE REPORT" if report else "INCIDENT HISTORY"
    print(fmt.header(title, 50))
    incidents = list_incidents(real_faults_only=True)
    if not incidents:
        print("\nNo real incidents recorded yet.")
        pause()
        return None

    page_size = 15 if report else 25
    filters = {}
    page = 0
    default = "Enter for latest match, 0 to go back" if report else "Enter or 0 to go back"
    while True:
        matches = filter_incidents(incidents, filters) if filters else incidents
        page_count = max(1, (len(matches) + page_size - 1) // page_size)
        offset = page * page_size
        visible = matches[offset:offset + page_size]
        if filters:
            print("\nFilters: " + "  ".join(f"{key}={value}" for key, value in filters.items()))
        if visible:
            print(f"\nPage {page + 1}/{page_count}  |  "
                  f"Real incidents {offset + 1}–{offset + len(visible)} of {len(matches)}")
        else:
            print("\nNo incidents match these filters.")
        for row, inc in enumerate(visible, start=1):
            status = fmt.incident_recovery_label(inc)
            lifecycle = fmt.incident_lifecycle(inc)
            scenario = inc.get("scenario", "")
            if report:
                print(f"{f'#{row}':<4} {inc['incident_id']}  -  {scenario}  -  {lifecycle} · {status}")
            else:
                severity = inc.get("severity_label", inc.get("severity", "unknown"))
                print(f"{f'#{row}':<4} {inc['incident_id']:<14} {inc.get('timestamp', ''):<26} "
                      f"{scenario:<28} [{severity:<8}] {lifecycle} · {status}")

        print("\n[n] Next page   [p] Previous page   [f] Filters")
        print("Enter a row (#1), incident ID (36 or 2026-36), or search text (ssh, live reco).")
        while True:
            try:
                choice = input(f"Select incident ({default}): ").strip()
            except EOFError:
                return None
            if choice == "0":
                return None
            if not choice:
                return matches[0] if report and matches else None

            navigation = choice.lower()
            if navigation in ("n", "next"):
                if page == page_count - 1:
                    print("Already on the last page.")
                    continue
                page += 1
                break
            if navigation in ("p", "previous"):
                if page == 0:
                    print("Already on the first page.")
                    continue
                page -= 1
                break
            if navigation.startswith(("#", "inc-")) or re.fullmatch(r"(?:[0-9]{4}-)?[0-9]+", choice):
                incident = resolve_incident(choice, matches, visible)
                if incident is not None:
                    return incident
                continue

            try:
                if navigation == "f":
                    print("Search with words like ssh or live reco. Combine with filters like state=open.")
                    print("Filters: service=, type=, severity=, state=open|closed|untracked.")
                    print("Press Enter at the filter prompt to clear the search.")
                    choice = input("Filters: ")
                filters = parse_incident_filters(choice)
            except ValueError as exc:
                print(exc)
                continue
            except EOFError:
                return None
            page = 0
            break


def show_incident_history():
    incident = choose_incident()
    if incident:
        _print_timeline(incident)
        pause()


def _print_timeline(incident: dict):
    print()
    print(fmt.section(incident.get("incident_id", "")))
    print()
    for line in fmt.incident_observation_lines(incident):
        print(line)
    print(f"Recovery       : {fmt.incident_recovery_label(incident)}")
    print()
    timeline = incident.get("timeline") or []
    if not timeline:
        print("(no timeline recorded for this incident)")
        return
    for event in timeline:
        print(fmt.timeline_line(event))
    duration = incident.get("duration_seconds")
    if duration is not None:
        print(f"\nTotal check time: {duration}s")


# --------------------------------------------------------------------------
# Menu 7: Generate Report
# --------------------------------------------------------------------------

def generate_report_menu():
    incident = choose_incident(report=True)
    if incident is None:
        return

    print()
    print(build_text_report(incident))
    paths = save_report(incident)
    print(f"\nSaved: {', '.join(str(p) for p in paths)}")
    pause()


# --------------------------------------------------------------------------
# Menu 8 & 9: Configuration / Help
# --------------------------------------------------------------------------

def show_configuration(config: dict):
    print(fmt.header("CONFIGURATION", 50))
    print("\nConfig file: config/config.json")
    print("\nCurrent effective configuration:\n")
    import json as _json
    print(_json.dumps(config, indent=2))
    print("\nEdit config/config.json and restart the application to change settings.")
    print("Note: simulation.safe_mode is always forced to true for safety.")
    pause()


def show_help():
    print(fmt.header("HELP", 50))
    print("""
FailSafe Medic monitors Linux services and system resources, can safely
simulate common failures for demonstration, diagnoses problems using a
structured rules engine, and can (optionally, with confirmation) perform
safe recovery actions such as restarting a configured service.

Modes:
  SIMULATION - fabricated failure state, no real changes, always safe.
  DRY-RUN    - real system state, shows what recovery WOULD do, no changes.
  LIVE       - real system state, may perform real recovery actions after
               explicit confirmation. Default answer to any prompt is No.

Menu guide:
  1. Live System Monitor  - auto-refreshing CPU, memory, disk and network status.
  2. Service Monitor      - auto-refreshing status of configured services.
  3. Failure Simulator    - safely simulate 6 failure scenarios.
  4. Diagnose System      - read-only CPU, disk and network checks.
  5. Recovery Center      - real recovery, with confirmation (LIVE mode).
  6. Incident History     - browse real faults and view timelines.
  7. Generate Report      - browse real incidents and save a .txt and .json report.
  8. Configuration        - view current configuration.
  9. Help                 - this screen.

Use n and p to page through incidents and f to filter in options 6 and 7.

CLI flags (optional):
  python3 main.py --monitor
  python3 main.py --simulate service_failure|high_cpu|disk_full|network_failure|log_full|generic_failure
  python3 main.py --diagnose
  python3 main.py --report [incident_id]
  python3 main.py --dry-run   (combine with --simulate for dry-run recovery)
""")
    pause()


# --------------------------------------------------------------------------
# Shared result printer
# --------------------------------------------------------------------------

def _print_pipeline_result(result):
    d = result.diagnosis
    print()
    print(fmt.section("DIAGNOSIS"))
    print(f"Failure  : {d.failure.value}")
    print(f"Severity : {fmt.status_word(d.severity.value)}")
    for e in d.evidence:
        print(f"  - {e}")

    print()
    print(fmt.section("RECOVERY"))
    print(f"Planned action: {result.recovery_plan.action}")
    if result.recovery_result:
        print(f"Outcome       : {fmt.recovery_label(result.recovery_result.outcome.value)}")
        print(f"Attempts      : {result.recovery_result.attempts}/{result.recovery_result.max_attempts}")
        for detail in result.recovery_result.details:
            print(f"  - {detail}")

    if result.verification_result:
        print()
        print(fmt.section("VERIFICATION"))
        print(f"Summary: {result.verification_result.summary}")
        print()
    outcome = result.recovery_result.outcome.value if result.recovery_result else None
    print(f"Final Result: {fmt.recovery_label(result.final_status, outcome)}")

    if result.incident_id:
        print(f"\nIncident: {result.incident_id}")


# --------------------------------------------------------------------------
# Main menu loop
# --------------------------------------------------------------------------

MAIN_MENU_TEXT = """
1. Live System Monitor
2. Service Monitor
3. Failure Simulator
4. Diagnose System
5. Recovery Center
6. Incident History
7. Generate Report
8. Configuration
9. Help
0. Exit
"""


def quick_health_word(config: dict) -> str:
    try:
        cpu_state = cpu_monitor.get_cpu_state(sample_interval=0.1, top_n=0)
        disk_state = disk_monitor.get_disk_state("/")
        mem_state = memory_monitor.get_memory_state()
        return system_health(cpu_state, mem_state, disk_state, config).status
    except Exception:
        return "UNKNOWN"


def interactive_menu(config: dict):
    while True:
        health = quick_health_word(config)
        print(fmt.header("FAILSAFE MEDIC", 54))
        print(fmt.C.DIM + "Linux Fault Detection & Recovery".center(54) + fmt.C.RESET)
        print()
        print(f"System Status: {fmt.status_word(health)}")
        print(MAIN_MENU_TEXT)

        try:
            choice = input("Select an option: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting FailSafe Medic. Goodbye.")
            break

        if choice == "1":
            show_live_monitor(config)
        elif choice == "2":
            show_service_monitor(config)
        elif choice == "3":
            run_failure_simulator(config)
        elif choice == "4":
            run_diagnose_system(config)
        elif choice == "5":
            run_recovery_center(config)
        elif choice == "6":
            show_incident_history()
        elif choice == "7":
            generate_report_menu()
        elif choice == "8":
            show_configuration(config)
        elif choice == "9":
            show_help()
        elif choice == "0":
            print("\nExiting FailSafe Medic. Goodbye.")
            break
        else:
            print(fmt.alert("Invalid option. Please choose a number from the menu.", "WARNING"))
            pause()


# --------------------------------------------------------------------------
# CLI mode
# --------------------------------------------------------------------------

CLI_SIMULATE_MAP = {
    "service_failure": lambda c: simulator.simulate_web_service_failure(_pick_web_service(c)),
    "high_cpu": lambda c: simulator.simulate_high_cpu(),
    "disk_full": lambda c: simulator.simulate_disk_nearly_full(),
    "network_failure": lambda c: simulator.simulate_network_failure("no_route"),
    "log_full": lambda c: simulator.simulate_log_partition_full(),
    "generic_failure": lambda c: simulator.simulate_generic_service_failure(_pick_any_service(c) or "example-service"),
}


def run_cli(args, config: dict) -> int:
    if args.monitor:
        cpu_state = cpu_monitor.get_cpu_state(top_n=0)
        disk_state = disk_monitor.get_disk_state("/")
        net_state = network_monitor.get_network_state()
        mem_state = memory_monitor.get_memory_state()
        print(f"Hostname : {sysutil.get_hostname()}")
        cpu_label = f"{cpu_state['cpu_percent']}%" if "cpu_percent" in cpu_state else cpu_state.get("error", "Unavailable")
        print(f"CPU      : {cpu_label}")
        for name, state in (("Memory", mem_state), ("Disk (/)", disk_state)):
            usage = f"{state['percent_used']}%" if state.get("available") else state.get("error", "Unavailable")
            print(fmt.kv_line(name, usage, key_width=9))
        print(f"Network  : {network_status(net_state)}")
        health = system_health(cpu_state, mem_state, disk_state, config)
        print(f"Overall  : {health.status}")
        return 0

    if args.simulate:
        builder = CLI_SIMULATE_MAP.get(args.simulate)
        if not builder:
            print(f"Unknown scenario '{args.simulate}'. Choices: {', '.join(CLI_SIMULATE_MAP)}")
            return 2
        incident = builder(config)
        run_mode = RunMode.DRY_RUN if args.dry_run else RunMode.SIMULATION
        result = run_incident_pipeline(
            scenario_name=incident.scenario.value,
            check_type=incident.check_type,
            state=incident.state,
            config=config,
            mode=run_mode,
            detection_source="CLI --simulate",
            confirm_callback=confirm,
            execute=True,
        )
        _print_pipeline_result(result)
        return 0

    if args.diagnose:
        run_diagnose_system(config)
        return 0

    if args.report is not None:
        incidents = list_incidents(real_faults_only=True)
        if not incidents:
            print("No real incidents recorded yet.")
            return 1
        incident = resolve_incident(args.report, incidents) if args.report else incidents[0]
        if incident is None:
            return 1
        print(build_text_report(incident))
        paths = save_report(incident)
        print(f"\nSaved: {', '.join(str(p) for p in paths)}")
        return 0

    return -1  # signal: no CLI flag matched, fall through to interactive menu


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="failsafe-medic",
        description="FailSafe Medic - Linux Fault Detection & Recovery",
    )
    parser.add_argument("--monitor", action="store_true", help="Print a one-shot system status snapshot.")
    parser.add_argument("--simulate", metavar="SCENARIO",
                         help=f"Run a failure simulation. Choices: {', '.join(CLI_SIMULATE_MAP)}")
    parser.add_argument("--diagnose", action="store_true", help="Run a live, read-only diagnosis pass.")
    parser.add_argument("--report", metavar="INCIDENT_ID", nargs="?", const="",
                         help="Report a real incident by full ID, year-number, or incident number (default: latest).")
    parser.add_argument("--dry-run", action="store_true",
                         help="Combine with --simulate/--diagnose to force dry-run (no execution).")
    return parser


def main():
    config = load_config()
    parser = build_arg_parser()
    args = parser.parse_args()

    any_cli_flag = any([args.monitor, args.simulate, args.diagnose, args.report is not None])
    if any_cli_flag:
        exit_code = run_cli(args, config)
        sys.exit(0 if exit_code == -1 else exit_code)

    interactive_menu(config)


if __name__ == "__main__":
    main()
