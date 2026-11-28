#!/usr/bin/env bash
set -eu

root="$(cd -- "$(dirname -- "$0")" && pwd)"
if [[ -x "$root/runtime/bin/python3.12" ]]; then
    python_bin="$root/runtime/bin/python3.12"
elif command -v python3.12 >/dev/null 2>&1; then
    python_bin=python3.12
elif command -v python3 >/dev/null 2>&1; then
    python_bin=python3
else
    printf 'Install 64-bit Python 3.12 before starting NetSense AI.\n' >&2
    exit 1
fi

exec "$python_bin" "$root/scripts/launch_release.py" "$@"
