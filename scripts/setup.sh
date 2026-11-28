#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
python_bin="${NETSENSE_PYTHON:-python3}"
"$python_bin" -m venv .venv
runtime=(.venv/bin/python)
requirements=backend/requirements.in
if "${runtime[@]}" -c 'import sys; exit(not (sys.platform == "linux" and sys.version_info[:2] == (3, 12)))'; then
  requirements=backend/requirements-linux-py312.lock
fi
"${runtime[@]}" -m pip install --disable-pip-version-check -r "$requirements"
npm --prefix frontend ci --no-fund
npm --prefix frontend run build
