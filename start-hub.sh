#!/bin/sh
# Runs a GrowWell hub on macOS or Linux. The first run needs internet to install.
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "GrowWell needs Python 3.10 or newer."; exit 1; }
if [ ! -f .venv/ready ]; then
  echo "Installing GrowWell. This happens once."
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --disable-pip-version-check -q -r server/requirements.txt
  touch .venv/ready
fi
export GROWWELL_DATA="${GROWWELL_DATA:-$PWD/growwell-data}"
cd server && exec ../.venv/bin/python -m growwell
