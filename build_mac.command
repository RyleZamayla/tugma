#!/bin/bash
# Builds the portable Mac app into  dist/Tugma/  (the same folder the Windows build uses,
# so the Mac app, the Windows app and one shared "workspace" can sit together on a USB stick),
# plus  dist/Tugma (Mac).zip  with no data in it.
#
#   double-click            builds for this Mac's processor (Apple Silicon or Intel)
#   ./build_mac.command intel   also builds an Intel version on an Apple Silicon Mac (needs Rosetta)
#
# Needs internet the first time. Uses a private Python 3.12 in .python-mac (see packaging/get_python_mac.sh),
# so the app also opens on older macOS versions than the one it was built on.
set -euo pipefail
cd "$(dirname "$0")"
OUT="dist/Tugma"

build_one() {   # $1 = arm64 | x86_64
  local arch="$1" name="Tugma" run=()
  if [ "$arch" = "x86_64" ] && [ "$(uname -m)" = "arm64" ]; then
    run=(arch -x86_64); name="Tugma (Intel Mac)"
  fi
  local py
  if [ -x packaging/get_python_mac.sh ]; then
    py="$(ARCH="$arch" packaging/get_python_mac.sh build)" || { echo "Couldn't get Python (see above)."; return 1; }
  else
    export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"
    py=""
    for cand in python3.12 python3.13 python3.11 python3.10 python3.14 python3.15 python3; do
      local p; p="$(command -v "$cand" 2>/dev/null)" || continue
      if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then py="$p"; break; fi
    done
    [ -n "$py" ] || { echo "Python 3.10 or newer is needed to build."; return 1; }
    echo "Note: using $py. An app built with it may only open on this macOS version or newer."
  fi
  local venv=".build-venv-mac-$arch"
  if [ ! -x "$venv/bin/python" ]; then
    echo "Setting up the build tools for $arch (first time only, a few minutes)..."
    ${run[@]+"${run[@]}"} "$py" -m venv "$venv"
  fi
  ${run[@]+"${run[@]}"} "$venv/bin/python" -m pip install -q --upgrade pip
  ${run[@]+"${run[@]}"} "$venv/bin/python" -m pip install -q pyinstaller .
  TUGMA_APP_NAME="$name" ${run[@]+"${run[@]}"} "$venv/bin/pyinstaller" packaging/paluwagan.spec --noconfirm --clean \
      --distpath "build/mac-$arch/dist" --workpath "build/mac-$arch/work"
  mkdir -p "$OUT"
  rm -rf "$OUT/$name.app"
  ditto "build/mac-$arch/dist/$name.app" "$OUT/$name.app"
  echo "Built $OUT/$name.app"
}

build_one "$(uname -m)"
if [ "${1:-}" = "intel" ] && [ "$(uname -m)" = "arm64" ]; then
  build_one x86_64
fi

# the portable app keeps its data in a "workspace" folder beside the app
mkdir -p "$OUT/workspace/statements"
cp "packaging/READ ME FIRST.txt" "$OUT/"
# zip only the app(s) and the read-me, never a workspace with data in it
rm -f "dist/Tugma (Mac).zip"
STAGE="build/mac-stage/Tugma"; rm -rf "build/mac-stage"; mkdir -p "$STAGE/workspace/statements"
for a in "$OUT"/*.app; do ditto "$a" "$STAGE/$(basename "$a")"; done
cp "packaging/READ ME FIRST.txt" "$STAGE/"
( cd build/mac-stage && ditto -c -k --norsrc --keepParent "Tugma" "../../dist/Tugma (Mac).zip" )
echo
echo "Done:"
echo "  $OUT/        – copy this folder to a USB stick (add the Windows app into the same folder)"
echo "  dist/Tugma (Mac).zip   – the empty app, no data – safe to give to someone"
read -r -p "Press Enter to close." _ || true
