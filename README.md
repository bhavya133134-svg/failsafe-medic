# FailSafe Medic

FailSafe Medic is a Python terminal application for monitoring one Linux host, diagnosing common faults, and tracking recovery. It was built as a college mini-project for a systemd-based Linux environment such as Kali or Ubuntu.

## Run the project

Requirements include Python 3.10+ and Linux. Live service checks use systemd. The program uses the Python standard library.

From the repository root:

```bash
python3 main.py
```

## Try the demo

| Menu | What to show |
| --- | --- |
| 1 and 2 | Live CPU, memory, disk, network, and systemd service readings. Both screens refresh and display the latest update time. |
| 3 | Simulate a web-service failure. The result appears on screen and the real incident counter stays untouched. |
| 4 | Diagnose real CPU, disk, and network conditions. The menu shows the severity, evidence, and suggested action. |
| 5 | Check a configured service and review the recovery plan. |
| 6 and 7 | Search for real incidents, inspect a timeline, and export a text and JSON report. |

Try the simulator from the command line with `python3 main.py --simulate service_failure`. In Incident History or Generate Report, try a filter such as `type=DISK_CRITICAL state=open`, or search by a service name such as `ssh`.

## Diagnosis, recovery, and records

Live probes and the simulator supply observations to the same rule-based diagnosis and recovery pipeline. Live service restart requires an allowlisted service, an enabled recovery setting, and explicit user confirmation. Auto-restart is disabled by default. After a successful restart, verification checks the service's active state.

Repeated detections for one resource update its open incident. A healthy follow-up closes it. Generated logs and reports stay local in `logs/` and `reports/`.

## Team roles

| Role | Responsibility |
| --- | --- |
| B | Diagnosis, recovery, verification, integration, and demo coordination. |
| P | Read-only Linux probes, Live System Monitor, and Service Monitor. |
| Y | Simulation, incident history, reporting, menu and CLI, and tests. |

## Tests and documentation

```bash
bash run_tests.sh
```

The suite covers diagnosis, recovery policy, simulation, incident tracking, and health scoring. See the [user guide](docs/user-guide.md) and [test plan](docs/test-plan.md).

## License

[MIT](LICENSE)
