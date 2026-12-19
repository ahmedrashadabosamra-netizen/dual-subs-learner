#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. On Ubuntu run: sudo apt install python3 python3-venv"
  exit 1
fi
if ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
  echo "Python's venv module is missing. On Ubuntu run: sudo apt install python3-venv"
  exit 1
fi

if [ ! -x .venv/bin/python ] || [ ! -f .venv/.installed ]; then
  echo "First run: setting things up, this takes a few minutes..."
  rm -rf .venv
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
  touch .venv/.installed
fi
exec .venv/bin/python -m app
