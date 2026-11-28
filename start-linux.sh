#!/usr/bin/env bash
set -eu

if command -v python3.12 >/dev/null 2>&1; then
    python_bin=python3.12
elif command -v python3 >/dev/null 2>&1; then
    python_bin=python3
else
    printf 'Install 64-bit Python 3.12 before starting NetSense AI.\n' >&2
    exit 1
fi

exec "$python_bin" "$(dirname -- "$0")/scripts/launch_release.py" "$@"
