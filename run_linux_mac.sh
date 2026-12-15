#!/usr/bin/env bash
# Starts Engine Hub on Linux or macOS. First run makes a private Python folder (.venv) and installs what it needs.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r engine_hub/requirements.txt
fi
exec .venv/bin/python engine_hub/app.py "$@"
