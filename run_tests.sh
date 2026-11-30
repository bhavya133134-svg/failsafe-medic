#!/usr/bin/env bash
# Runs the FailSafe Medic test suite (no external test framework required).
set -e
cd "$(dirname "$0")"
echo "Running FailSafe Medic test suite..."
echo
for f in tests/test_diagnosis.py tests/test_recovery.py tests/test_simulator.py tests/test_monitor.py tests/test_health.py; do
    echo "==== $f ===="
    python3 "$f"
    echo
done
echo "All test files completed."
