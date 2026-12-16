#!/bin/bash
# Finds a Python the app can use on a Mac, or downloads one. Prints the path to python3 as the last line.
#
#   get_python_mac.sh            any installed Python 3.10+ is fine (running from source)
#   get_python_mac.sh build      always the private Python 3.12 below (building the portable app:
#                                Homebrew's Python only runs on the macOS version it was built for,
#                                so an app built with it may not open on older Macs)
#   ARCH=x86_64 ... build        the Intel version (to build an Intel app on an Apple Silicon Mac)
#
# The private Python is a standalone build of CPython 3.12 from python-build-standalone (the builds
# uv and other tools use). It's downloaded once into the project's .python-mac folder: nothing is
# installed on the Mac, no admin password is needed. Delete .python-mac to remove it.
# Each download is checked against a fixed SHA-256 (as published on the release page).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-run}"
ARCH="${ARCH:-$(uname -m)}"

REL=20261215
VER=3.12.16
case "$ARCH" in
  arm64|aarch64) TRIPLE=aarch64-apple-darwin; SHA=8f49cf65aeaf5f9e412ba809c8fd298bdd062e51995dcbe68fc566d70495ead4 ;;
  x86_64)        TRIPLE=x86_64-apple-darwin;  SHA=b97d29d167d50b9e266b853edfcf8a2ff7923fb063cdf72c7e8f62e4ea9fc2f6 ;;
  *) echo "Unknown Mac processor: $ARCH" >&2; exit 1 ;;
esac
URL="https://github.com/astral-sh/python-build-standalone/releases/download/$REL/cpython-$VER%2B$REL-$TRIPLE-install_only.tar.gz"
DEST="$ROOT/.python-mac/$TRIPLE"
PY="$DEST/python/bin/python3"

ok() { "$1" -c 'import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }

if [ -x "$PY" ] && ok "$PY"; then echo "$PY"; exit 0; fi

if [ "$MODE" != "build" ]; then
  export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"
  for cand in python3.12 python3.13 python3.11 python3.10 python3.14 python3.15 python3; do
    p="$(command -v "$cand" 2>/dev/null)" || continue
    if ok "$p"; then echo "$p"; exit 0; fi
  done
fi

echo "Downloading Python $VER for this Mac ($TRIPLE, about 22 MB) into .python-mac ..." >&2
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
if ! curl -fL --progress-bar -o "$TMP/py.tgz" "$URL"; then
  echo "Download failed. Check the internet connection and try again," >&2
  echo "or install Python 3.12 from https://www.python.org/downloads/macos/" >&2
  exit 1
fi
GOT="$(shasum -a 256 "$TMP/py.tgz" | cut -d' ' -f1)"
if [ "$GOT" != "$SHA" ]; then
  echo "The downloaded file isn't the expected one (checksum mismatch), so it was not used." >&2
  echo "Expected $SHA" >&2
  echo "Got      $GOT" >&2
  exit 1
fi
rm -rf "$DEST" && mkdir -p "$DEST"
tar -xzf "$TMP/py.tgz" -C "$DEST"
if ! ok "$PY"; then
  echo "Python was downloaded but doesn't start on this Mac. Try installing it from python.org instead." >&2
  exit 1
fi
echo "Python $VER is ready (in .python-mac)." >&2
echo "$PY"
