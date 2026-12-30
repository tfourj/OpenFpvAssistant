#!/bin/bash
# Starts the built app on GitHub, where no device is connected: packaging/check.sh DIST
set -euo pipefail

# It would read a device that is connected.
if [ -z "${CI:-}" ]; then echo "only runs on GitHub" >&2; exit 1; fi

case "$(uname -s)" in
  Darwin)
    app="$1/OpenFpvAssistant.app/Contents/MacOS/OpenFpvAssistant"
    log="$HOME/Library/Application Support/OpenFpvAssistant/log.txt" ;;
  Linux)
    app="$1/OpenFpvAssistant/OpenFpvAssistant"
    log="${XDG_CONFIG_HOME:-$HOME/.config}/OpenFpvAssistant/log.txt" ;;
  *)
    app="$1/OpenFpvAssistant/OpenFpvAssistant.exe"
    log="$(cygpath "$APPDATA")/OpenFpvAssistant/log.txt" ;;
esac

test -s "$1/OpenFpvAssistant/THIRD-PARTY-LICENSES.txt"

# Only a release may look for updates on its own.
found=$(find "$1" -name test-build.txt | head -n 1)
if [ "${GITHUB_REF_TYPE:-}" = tag ]; then [ -z "$found" ]; else [ -n "$found" ]; fi

# This fails without a device, but only gets that far if libusb was packed. The app for Windows prints nothing.
"$app" info || true
grep "no DJI device is connected" "$log"

if [ "$(uname -s)" = Linux ]; then
  # Stopped by the time limit if the window stays open.
  status=0
  output=$(timeout 20 xvfb-run -a "$app" app --demo 2>&1) || status=$?
  echo "$output"
  [ "$status" = 124 ] && ! grep -q "using the browser" <<< "$output"
fi
