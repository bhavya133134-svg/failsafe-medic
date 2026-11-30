"""
tests/test_monitor.py

Covers Test 1 (healthy system), Test 7 (invalid input handling at the
system-utility layer), and Test 8 (missing service does not crash).
Also verifies that simulated recovery returns its results without writing
an incident.
"""

from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.monitor import diagnose_state, run_incident_pipeline
from core.recovery import RunMode
from core import report, simulator
import main
from main import resolve_incident
from utils import logger
from utils import system as sysutil


def test_missing_service_does_not_crash_get_service_status():
    status = sysutil.get_service_status("definitely-not-a-real-service-xyz")
    assert status.installed is False
    assert status.active is False


def test_invalid_service_name_is_rejected_safely():
    status = sysutil.get_service_status("nginx; rm -rf /")
    assert status.installed is False
    assert status.active_state == "invalid_name"


def test_run_command_missing_binary_does_not_crash():
    result = sysutil.run_command(["definitely-not-a-real-binary-xyz"])
    assert result.ok is False
    assert result.error is not None


def test_full_pipeline_end_to_end_for_simulated_incident():
    incident = simulator.simulate_web_service_failure("nginx")
    config = {
        "services": ["nginx"],
        "thresholds": {"cpu_warning": 80, "cpu_critical": 90, "disk_warning": 80, "disk_critical": 90},
        "recovery": {"auto_restart_services": False, "max_restart_attempts": 2},
    }
    result = run_incident_pipeline(
        scenario_name=incident.scenario.value,
        check_type=incident.check_type,
        state=incident.state,
        config=config,
        mode=RunMode.SIMULATION,
        detection_source="unit-test",
    )
    assert result.incident_id is None
    assert result.diagnosis.failure.value == "SERVICE_DOWN"
    assert result.verification_result is not None
    assert result.verification_result.final_status.value == "RECOVERED"
    assert len(result.timeline) >= 4  # detection, diagnosis, recovery, verification stages
    assert all("time" in event and "event" in event for event in result.timeline)


def test_simulator_menu_and_cli_leave_real_incident_numbering_untouched():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        counter = root / ".incident_counter"
        log = root / "incidents.log"
        with patch.multiple(logger, INCIDENTS_DIR=root / "incidents",
                            COUNTER_FILE=counter, INCIDENTS_HUMAN_LOG=log):
            def record_cpu_fault():
                return run_incident_pipeline(
                    "CPU Check", "cpu", {"cpu_percent": 99}, {}, RunMode.DRY_RUN, "test", execute=False,
                ).incident_id

            first_id = record_cpu_fault()
            year, _ = first_id.rsplit("-", 1)
            assert first_id == f"{year}-0001"
            first_counter = counter.read_text()
            first_log = log.read_text()
            with redirect_stdout(StringIO()) as output:
                with patch("builtins.input", side_effect=["1", ""]):
                    main.run_failure_simulator({"services": ["nginx"]})
                for dry_run in (False, True):
                    args = SimpleNamespace(monitor=False, simulate="service_failure", dry_run=dry_run)
                    assert main.run_cli(args, {"services": ["nginx"]}) == 0
            assert "SERVICE_DOWN" in output.getvalue()
            assert counter.read_text() == first_counter and log.read_text() == first_log
            assert [item["incident_id"] for item in logger.list_incidents()] == [first_id]

            run_incident_pipeline("CPU Check", "cpu", {"cpu_percent": 5}, {}, RunMode.DRY_RUN, "test", execute=False)
            assert record_cpu_fault() == f"{year}-0002"


def test_healthy_service_pipeline_reports_not_applicable():
    healthy_state = {"name": "nginx", "installed": True, "active": True,
                      "active_state": "active", "sub_state": "running"}
    config = {
        "services": ["nginx"],
        "thresholds": {"cpu_warning": 80, "cpu_critical": 90, "disk_warning": 80, "disk_critical": 90},
        "recovery": {"auto_restart_services": False, "max_restart_attempts": 2},
    }
    result = run_incident_pipeline(
        scenario_name="Healthy Check",
        check_type="service",
        state=healthy_state,
        config=config,
        mode=RunMode.DRY_RUN,
        detection_source="unit-test",
    )
    assert result.diagnosis.failure.value == "NONE"
    assert result.verification_result.final_status.value == "NOT_APPLICABLE"


def test_annual_incident_ids_sort_numerically_and_survive_counter_loss():
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        counter = folder / ".incident_counter"
        with patch.multiple(logger, INCIDENTS_DIR=folder, COUNTER_FILE=counter):
            with patch.object(logger, "datetime") as clock:
                clock.now.return_value = datetime(2026, 12, 31)
                counter.write_text('{"year": 2026, "count": 9998}')
                for expected in ("INC-2026-9999", "INC-2026-10000"):
                    incident_id = logger.next_incident_id()
                    assert incident_id == expected
                    (folder / f"{incident_id}.json").write_text("{}")

                counter.unlink()
                assert logger.next_incident_id() == "INC-2026-10001"
                clock.now.return_value = datetime(2027, 1, 1)
                incident_id = logger.next_incident_id()
                assert incident_id == "INC-2027-0001"
                (folder / f"{incident_id}.json").write_text("{}")
            incidents = logger.list_incidents()
            assert [item["incident_id"] for item in incidents] == [
                "INC-2027-0001", "INC-2026-10000", "INC-2026-9999",
            ]
            assert resolve_incident("10000", incidents) is incidents[1]


def test_real_incident_filters_and_shortcuts_cover_legacy_records():
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        records = {
            "INC-2027-0001": '{"mode": "LIVE", "incident_type": "SERVICE_DOWN"}',
            "INC-2026-0001": '{"mode": "DRY_RUN", "incident_type": "DISK_CRITICAL"}',
            "INC-2026-0002": '{"mode": "SIMULATION"}',
            "INC-2026-0003": '{"mode": "DRY_RUN", "detection_source": "CLI --simulate"}',
            "INC-2026-0004": '{"mode": "DRY_RUN", "detection_source": "Failure Simulator"}',
            "INC-2026-0005": '{"incident_type": "NONE", "final_status": "NOT_EXECUTED"}',
            "INC-2026-0036": '{"incident_type": "HIGH_CPU"}',
        }
        for incident_id, record in records.items():
            (folder / f"{incident_id}.json").write_text(record)
        with patch.object(logger, "INCIDENTS_DIR", folder):
            incidents = logger.list_incidents(real_faults_only=True)

        assert [item["incident_id"] for item in incidents] == [
            "INC-2027-0001", "INC-2026-0036", "INC-2026-0001",
        ]
        assert resolve_incident("#1", incidents, incidents[:1]) is incidents[0]
        assert resolve_incident("36", incidents) is incidents[1]
        assert resolve_incident("2026-1", incidents) is incidents[2]
        assert resolve_incident("inc-2026-0001", incidents) is incidents[2]
        with redirect_stdout(StringIO()) as output:
            assert resolve_incident("1", incidents) is None
            assert resolve_incident("INC-2026-0003", incidents) is None
        assert "2027-0001" in output.getvalue()
        assert "2026-0001" in output.getvalue()


def test_incident_pagination_selects_a_row_on_the_current_page():
    incidents = [
        {"incident_id": f"INC-2026-{number:04d}"}
        for number in range(30, 0, -1)
    ]
    with patch.object(main, "list_incidents", return_value=incidents) as load:
        with redirect_stdout(StringIO()) as output:
            with patch("builtins.input", side_effect=["p", "n", "n", "p", "n", "#1"]):
                assert main.choose_incident() is incidents[25]
            with patch("builtins.input", side_effect=["n", "#1"]):
                assert main.choose_incident(report=True) is incidents[15]
            with patch("builtins.input", side_effect=["n", ""]):
                assert main.choose_incident(report=True) is incidents[0]
    assert load.call_args_list == [call(real_faults_only=True)] * 3
    assert "Already on the first page." in output.getvalue()
    assert "Already on the last page." in output.getvalue()
    assert "Real incidents 26–30 of 30" in output.getvalue()


def test_both_monitors_refresh_after_a_timeout_and_accept_back():
    config = {"monitoring_interval": 3}
    for screen, renderer in (
        (main.show_live_monitor, "_print_system_status"),
        (main.show_service_monitor, "_print_service_status"),
    ):
        with patch.object(main, renderer) as render, patch.object(main.sys.stdin, "isatty", return_value=True):
            with patch.object(main, "select", side_effect=[([], [], []), ([main.sys.stdin], [], [])]) as wait:
                with patch("builtins.input", return_value="0") as read, redirect_stdout(StringIO()):
                    screen(config)
        assert render.call_args_list == [call(config), call(config)]
        assert wait.call_args_list == [call([main.sys.stdin], [], [], 3)] * 2
        read.assert_called_once()


def test_repeated_disk_fault_closes_on_healthy_check_and_reopens_with_new_id():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        with patch.multiple(logger, INCIDENTS_DIR=root / "incidents",
                            COUNTER_FILE=root / ".incident_counter", INCIDENTS_HUMAN_LOG=root / "log"):
            def check(percent: int, *, mount: str = "/"):
                state = {"available": True, "percent_used": percent, "mount": mount}
                return run_incident_pipeline("Disk Check", "disk", state, {}, RunMode.DRY_RUN, "test", execute=False)

            incident_id = check(83).incident_id
            assert incident_id
            for _ in range(4):
                assert check(97).incident_id == incident_id
            separate = check(95, mount="/home").incident_id
            assert separate and separate != incident_id
            unavailable = run_incident_pipeline(
                "Disk Check", "disk", {"available": False, "error": "Timed out", "mount": "/"},
                {}, RunMode.DRY_RUN, "test", execute=False,
            )
            assert unavailable.incident_id is None
            tracked = logger.load_incident(incident_id)
            assert tracked["lifecycle"] == "OPEN" and tracked["times_detected"] == 5
            recovered = check(21)
            assert recovered.incident_id == incident_id and recovered.final_status == "RECOVERED"
            closed = logger.load_incident(incident_id)
            assert closed["lifecycle"] == "CLOSED"
            assert closed["times_detected"] == 5
            assert closed["last_seen"] == tracked["last_seen"]
            assert closed["first_seen"] == tracked["first_seen"]
            assert "Times detected : 5" in report.build_text_report(closed)
            assert logger.load_incident(separate)["lifecycle"] == "OPEN"
            assert check(21).incident_id is None
            assert check(95).incident_id != incident_id


def test_shared_filters_select_and_display_plain_language_recovery():
    newest = {"incident_id": "INC-2026-0002", "lifecycle": "CLOSED"}
    ssh = {"incident_id": "INC-2026-0001", "system_state": {"name": "ssh.service"},
           "lifecycle": "OPEN", "incident_type": "GENERIC_SERVICE_FAILURE", "severity": "HIGH",
           "final_status": "MANUAL_INTERVENTION_REQUIRED", "recovery_result": {"outcome": "USER_DECLINED"}}
    for report_mode, choice in ((False, "#1"), (True, "")):
        with patch.object(main, "list_incidents", return_value=[newest, ssh]):
            with patch("builtins.input", side_effect=["f", "service=ssh severity=high state=open "
                                                      "type=generic_service_failure", choice]):
                with redirect_stdout(StringIO()) as output:
                    assert main.choose_incident(report=report_mode) is ssh
        assert "Restart declined" in output.getvalue()
        assert "MANUAL_INTERVENTION_REQUIRED" not in output.getvalue()
    assert ssh["recovery_result"]["outcome"] == "USER_DECLINED"


def test_both_incident_menus_accept_plain_searches():
    incidents = [
        {"incident_id": "INC-2026-0003", "scenario": "Disk Check"},
        {"incident_id": "INC-2026-0002", "scenario": "Live Recovery Check (nginx)"},
        {"incident_id": "INC-2026-0001", "scenario": "Live Recovery Check (ssh)", "lifecycle": "OPEN"},
    ]
    for report_mode in (False, True):
        for choices, expected in (
            (["f", "ssh", "#1"], incidents[2]),
            (["live reco", "#1"], incidents[1]),
            (["SSH state=open", "#1"], incidents[2]),
            (["f", "nonexistent", "f", "", "#1"], incidents[0]),
        ):
            with patch.object(main, "list_incidents", return_value=incidents):
                with patch("builtins.input", side_effect=choices), redirect_stdout(StringIO()):
                    assert main.choose_incident(report=report_mode) is expected


def test_service_incident_stays_open_after_decline_and_closes_after_verified_restart():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        settings = {"services": ["ssh"], "recovery": {"auto_restart_services": True}}
        state = {"name": "ssh", "installed": True, "active": False, "active_state": "failed"}
        with patch.multiple(logger, INCIDENTS_DIR=root / "incidents",
                            COUNTER_FILE=root / ".incident_counter", INCIDENTS_HUMAN_LOG=root / "log"):
            with patch.object(sysutil, "restart_service", return_value=sysutil.CommandResult(ok=True)) as restart:
                declined = run_incident_pipeline(
                    "Service check", "service", state, settings, RunMode.LIVE, "test", confirm_callback=lambda _: False,
                )
                restart.assert_not_called()
                assert logger.load_incident(declined.incident_id)["lifecycle"] == "OPEN"
                with patch.object(sysutil, "get_service_status", return_value=sysutil.ServiceStatus("ssh", True, True)):
                    recovered = run_incident_pipeline(
                        "Service check", "service", state, settings, RunMode.LIVE, "test", confirm_callback=lambda _: True,
                    )
                restart.assert_called_once_with("ssh")
            incident = logger.load_incident(recovered.incident_id)
    assert recovered.incident_id == declined.incident_id
    assert incident["lifecycle"] == "CLOSED" and incident["times_detected"] == 2
    assert incident["recovery_result"]["outcome"] == "SUCCESS"
    assert incident["final_status"] == "RECOVERED"


def test_unavailable_probes_and_service_journal_are_visible_in_monitors():
    failed = sysutil.ServiceStatus("ssh", False, False, error="Timed out")
    journal = sysutil.CommandResult(ok=True, stdout="sshd failed to start")
    with patch.object(main.sysutil, "get_service_status", return_value=failed):
        with patch.object(main.sysutil, "get_service_journal", return_value=journal) as fetch:
            with patch.object(main.sys.stdin, "isatty", return_value=False), \
                 patch("builtins.input", side_effect=["j ssh", "", "0"]), redirect_stdout(StringIO()) as output:
                main.show_service_monitor({"services": ["ssh"]})
    assert "Last updated:" in output.getvalue()
    assert "Timed out" in output.getvalue()
    assert "sshd failed to start" in output.getvalue()
    fetch.assert_called_once_with("ssh")

    missing = sysutil.CommandResult(ok=False, error="timeout")
    with patch.object(sysutil, "run_command", return_value=missing):
        assert main.disk_monitor.get_disk_state("/")["error"] == "Timed out"
        assert main.network_monitor.get_network_state()["error"] == "Timed out"


def test_disk_evidence_is_ranked_by_size_and_cpu_evidence_lists_processes():
    du = sysutil.CommandResult(ok=True, stdout="100\t/small\n2000\t/big\n1500\t/mid\n3600\t/")
    with patch.object(sysutil, "run_command", return_value=du):
        assert [path for path, _ in sysutil.get_large_paths("/")] == ["/big", "/mid", "/small"]
    processes = [
        sysutil.ProcessInfo("12", "root", 80.0, "process-one"),
        sysutil.ProcessInfo("40", "user", 20.0, "process-two"),
    ]
    with patch.object(sysutil, "get_cpu_percent", return_value=99.0):
        with patch.object(sysutil, "get_top_cpu_processes", return_value=processes):
            state = main.cpu_monitor.get_cpu_state()
    evidence = " ".join(diagnose_state("cpu", state, {}).evidence)
    assert "process-one" in evidence and "process-two" in evidence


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
