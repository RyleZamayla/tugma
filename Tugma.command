#!/bin/bash
# Double-click this file in Finder to open Tugma (the Paluwagan reconciler).
# First run sets up a private Python environment (needs internet once). If this Mac has no
# Python 3.10+, a private copy is downloaded into .python-mac first (see packaging/get_python_mac.sh).
cd "$(dirname "$0")" || exit 1

# Finder/Terminal often don't have Homebrew on PATH, and macOS's own python3 is 3.9.
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"

is_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }

PY=""
for cand in python3.13 python3.12 python3.11 python3.10 python3.14 python3.15 python3; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  if is_ok "$p"; then PY="$p"; break; fi
done
if [ -z "$PY" ] && [ -x packaging/get_python_mac.sh ]; then
  # no suitable Python: download a private copy into .python-mac (no install, no admin password)
  PY="$(packaging/get_python_mac.sh)" || PY=""
fi
if [ -z "$PY" ]; then
  echo "Python 3.10 or newer is needed (this Mac only has an older one)."
  echo "Install it with:  brew install python@3.12   (or from python.org), then try again."
  read -r -p "Press Enter to close." _; exit 1
fi

# Throw away a venv built with an old Python or left half-installed.
if [ -d .venv ] && { ! is_ok .venv/bin/python || [ ! -x .venv/bin/paluwagan ]; }; then
  rm -rf .venv
fi

if [ ! -x .venv/bin/paluwagan ]; then
  echo "First run: installing with $("$PY" --version) (about a minute)…"
  "$PY" -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -e . || {
    rm -rf .venv
    echo "Install failed."; read -r -p "Press Enter to close." _; exit 1; }
elif ! .venv/bin/python -c "import webview" >/dev/null 2>&1; then
  echo "Updating (adds the window version of the app, about a minute)…"
  .venv/bin/pip install -q -e . || { echo "Update failed."; read -r -p "Press Enter to close." _; exit 1; }
fi
mkdir -p workspace/statements
echo "Opening Tugma… (you can close this Terminal window)"
nohup .venv/bin/paluwagan "${1:-workspace}" >/dev/null 2>&1 &
disown
sleep 2
