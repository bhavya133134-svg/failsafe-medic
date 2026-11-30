# Test Plan — FailSafe Medic

Run the full suite with `./run_tests.sh` (uses only the Python standard library,
no pytest dependency required — each test file is also directly executable).

| # | Test | Covered By | Expected Result | Status |
|---|---|---|---|---|
| 1 | Normal healthy system | `tests/test_diagnosis.py::test_healthy_service_reports_none`, `tests/test_monitor.py::test_healthy_service_pipeline_reports_not_applicable`, manual `--monitor` run | `HEALTHY` reported; `Diagnosis.failure == NONE`; pipeline final status `NOT_APPLICABLE` | PASS |
| 2 | Simulated service failure | `tests/test_simulator.py::test_web_service_failure_scenario`, `tests/test_monitor.py::test_full_pipeline_end_to_end_for_simulated_incident` | Detected → Diagnosed (`SERVICE_DOWN`) → Recovered (simulated) → Verified (`RECOVERED`) | PASS |
| 3 | Simulated high CPU | `tests/test_diagnosis.py::test_high_cpu_critical`, `tests/test_simulator.py::test_high_cpu_scenario` | `HIGH_CPU` / `CRITICAL`; top process info present; recommended action `investigate_process` (advisory) | PASS |
| 4 | Simulated disk nearly full | `tests/test_diagnosis.py::test_disk_critical`, `tests/test_simulator.py::test_disk_nearly_full_scenario` | `DISK_CRITICAL`; safe cleanup recommendation only, no deletion | PASS |
| 5 | Simulated network failure | `tests/test_diagnosis.py::test_network_*`, `tests/test_simulator.py::test_network_failure_scenario_variants_are_distinguished` | Distinguishes interface-down / no-route / DNS-failure / unreachable; connectivity info shown | PASS |
| 6 | Recovery failure / retry limit | `tests/test_recovery.py::test_retry_limit_is_respected_and_finite` | Retry attempts bounded by `max_restart_attempts`; final outcome `FAILED`, never an infinite loop | PASS |
| 7 | Invalid input | `tests/test_monitor.py::test_run_command_missing_binary_does_not_crash`, manual interactive-menu run with option `99` | Friendly warning shown; application continues; no crash | PASS |
| 8 | Missing service | `tests/test_diagnosis.py::test_missing_service_does_not_crash`, `tests/test_monitor.py::test_missing_service_does_not_crash_get_service_status` | Reported as "not installed"; no crash | PASS |
| 9 | Unauthorized/unconfigured service in LIVE mode | `tests/test_recovery.py::test_unauthorized_service_refused` | `UNAUTHORIZED_SERVICE`; no restart attempted | PASS |
| 10 | User declines real recovery confirmation | `tests/test_recovery.py::test_user_decline_makes_no_change`, `test_default_confirmation_is_no_when_no_callback_provided` | `USER_DECLINED`; zero attempts; default answer is "No" | PASS |
| 11 | Simulation mode never executes real commands | `tests/test_recovery.py::test_simulation_mode_never_executes_real_command` | Outcome `SIMULATED_SUCCESS`; details explicitly say no real change was made | PASS |
| 12 | Dry-run mode never executes | `tests/test_recovery.py::test_dry_run_mode_never_executes` | Outcome `DRY_RUN_ONLY` | PASS |
| 13 | Advisory-only actions never execute anything, even in LIVE mode | `tests/test_recovery.py::test_advisory_actions_never_execute_anything` | Outcome `DRY_RUN_ONLY`, zero attempts | PASS |
| 14 | Invalid/malicious service name rejected before reaching systemctl | `tests/test_monitor.py::test_invalid_service_name_is_rejected_safely` | `active_state == "invalid_name"`; `installed == False` | PASS |
| 15 | Log Partition Full distinguished from generic disk-full | `tests/test_diagnosis.py::test_log_partition_full_detected_separately_from_generic_disk` | `LOG_PARTITION_FULL`, action `suggest_log_rotation` (not generic cleanup) | PASS |

## Manual/Demo Verification Checklist

In addition to the automated suite, the following were manually verified against
a running Ubuntu container during development:

- `python3 main.py --monitor` prints a one-shot dashboard snapshot and exits 0.
- `python3 main.py --simulate <scenario>` shows results for all six scenarios
  without writing an incident or using an incident ID.
- `python3 main.py --diagnose` runs entirely read-only and does not create a
  recovery attempt.
- `python3 main.py --report` prints and saves a formatted report for the most
  recent real incident.
- With a real fault recorded, Incident History opens the timeline and Generate
  Report saves matching `.txt` and `.json` files in `reports/`. Both menus hide
  simulator runs.
- Selecting an out-of-range main-menu option (e.g. `99`) shows a warning and
  redisplays the menu instead of crashing.

## Result Summary

Run all automated tests with `bash run_tests.sh`. Test files can also be run
individually, for example with `python3 tests/test_recovery.py`.
