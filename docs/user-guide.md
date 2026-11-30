# User Guide — FailSafe Medic

## Starting the Application

```bash
python3 main.py
```

You'll see the main menu:

```
======================================================
                    FAILSAFE MEDIC
           Linux Fault Detection & Recovery
======================================================

System Status: ✓ HEALTHY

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

Select an option:
```

Type a number and press Enter. Invalid input just shows a warning and redisplays
the menu — nothing crashes.

## 1. Live System Monitor

Shows hostname, OS, uptime, CPU/memory/disk usage, network status, and a health
score based on resource usage. Both monitor screens refresh automatically in
the terminal every 10 seconds by default. Change `monitoring_interval` in
`config/config.json` to set the interval in seconds. Enter `r` to refresh
immediately or `0` to go back. Both monitors show the time of the latest
refresh and label missing readings `Timed out` or `Unavailable`.

## 2. Service Monitor

Shows whether each configured service is installed, active, or enabled, along
with its systemd substate. To read up to 20 recent journal lines, enter
`j SERVICE`, for example `j ssh`. The visible entries depend on your journal
permissions.

## 3. Failure Simulator

Pick one of six scenarios. FailSafe Medic fabricates a realistic-looking failure
condition (e.g. "nginx is failed") and runs it through the full diagnosis →
recovery → verification pipeline **in simulation mode**, so nothing on your real
system changes. You'll see the diagnosis, the planned recovery action, and the
final simulated result. Simulator runs display their results on screen and
leave incident history and numbering for real faults. Existing incident IDs
stay valid, including when older sequences contain gaps.

## 4. Diagnose System

Runs read-only CPU, disk, and network checks. CPU faults include the top
processes by CPU use. Disk faults include the affected mount and the largest
directories measured on that filesystem.

## 5. Recovery Center

Pick a configured service to check and, if it's down, attempt a real recovery.
This is **LIVE mode**: if a restart would actually change your system, you'll see:

```
⚠ REAL ACTION

REAL ACTION: Restart service 'nginx'. This will affect the running system. Continue?
Continue? [y/N]:
```

Pressing anything other than `y` cancels safely. Even if you confirm, the service
must be in your configured `services` list and `auto_restart_services` must be
`true` in `config/config.json`, or the action is refused/shown as dry-run only.

## 6. Incident History

Lists real faults, newest first, with their ID, timestamp, scenario, severity,
and final status. To view a timeline, enter a displayed row such as `#1`, an
incident number such as `36`, a year and number such as `2026-36`, or a full ID
such as `INC-2026-0036`. If multiple years have incident `36`, the menu shows the
matching IDs and asks you to include the year. The ID forms also find incidents
outside the displayed page. Enter `n` for the next page or `p` for the previous
page. A row shortcut such as `#1` selects from the current page.

Type `ssh` or `live reco` at the selection prompt to search. Enter `f` to see
the filter options. You can combine search text with a filter, for example
`ssh state=open`, or use `service=ssh severity=high` or `type=DISK_CRITICAL`.
Press Enter at the filter prompt to clear the search.

Diagnose System and Recovery Center update incidents. Repeated detections on
the same resource keep one ID, preserve its first seen time, and update the
last seen time and detection count. A healthy follow-up or verified restart closes the
incident. The next fault on that resource starts a new incident. Older records
without lifecycle information are labeled `Untracked`.

Sequences grow past four digits (`INC-2026-9999`, then `INC-2026-10000`).
The first allocated ID of each new year starts at `0001`. Older IDs remain valid.

## 7. Generate Report

Use the same page controls, filters, and shortcuts as Incident History. Press
Enter for the newest matching incident. The text report uses plain-language
recovery labels and the JSON report keeps the status codes. Reports are saved
to `reports/<incident_id>.txt` and `.json`.

## 8. Configuration

Shows the currently effective configuration (after defaults are applied). Edit
`config/config.json` directly and restart the app to change settings.

## 9. Help

An in-app summary of everything above.

## Command-Line Flags

For scripted demos or grading automation:

```bash
python3 main.py --monitor                      # one-shot status snapshot
python3 main.py --simulate service_failure      # run a scenario non-interactively
python3 main.py --simulate high_cpu --dry-run
python3 main.py --diagnose                      # read-only diagnosis pass
python3 main.py --report                        # report for most recent incident
python3 main.py --report INC-2026-0001
```

Valid `--simulate` values: `service_failure`, `high_cpu`, `disk_full`,
`network_failure`, `log_full`, `generic_failure`.
