#!/bin/bash
# Installs, updates and removes the app on GitHub: packaging/check_setup.sh SETUP.exe
set -euo pipefail

if [ -z "${CI:-}" ]; then echo "only runs on GitHub" >&2; exit 1; fi
export MSYS_NO_PATHCONV=1

setup=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
folder="$(cygpath "$LOCALAPPDATA")/Programs/OpenFpvAssistant"
shortcut="$(cygpath "$APPDATA")/Microsoft/Windows/Start Menu/Programs/OpenFpvAssistant.lnk"
desktop="$(cygpath "$(powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')")")/OpenFpvAssistant.lnk"
app=OpenFpvAssistant.exe
silent=(/VERYSILENT /SUPPRESSMSGBOXES /NORESTART)
is_running() { tasklist /FI "IMAGENAME eq $app" | grep -q "$app"; }
wait_for() { for _ in $(seq 30); do if "$@"; then return; fi; sleep 1; done; echo "waited too long: $*" >&2; return 1; }

echo "A busy app stays open"
timeout 60 python "$(dirname "$0")/check_close.py"

echo "Waits to be started, then installs with a desktop shortcut and starts the app"
"$setup" &
python "$(dirname "$0")/click_setup.py" install
timeout 60 tail --pid=$! -f /dev/null
test -s "$folder/$app" && test -e "$shortcut" && test -e "$desktop"
wait_for is_running
sleep 3

echo "Leaves a running app alone"
if timeout 60 "$setup" "${silent[@]}"; then echo "installed over a running app" >&2; exit 1; fi
is_running

echo "Closes the app when asked to, does not bring back a deleted desktop shortcut and leaves the app closed"
rm "$desktop"
"$setup" &
python "$(dirname "$0")/click_setup.py" update
timeout 60 tail --pid=$! -f /dev/null
sleep 3
test ! -e "$desktop"
if is_running; then echo "the app was started" >&2; exit 1; fi

echo "Updates and removes old files"
touch "$folder/_internal/old-file"
timeout 90 "$setup" "${silent[@]}"
test ! -e "$folder/_internal/old-file" && test -d "$folder/_internal"
if is_running; then echo "a silent update started the app" >&2; exit 1; fi

echo "Uninstalls and keeps the settings"
saved="$(cygpath "$APPDATA")/OpenFpvAssistant"
test -d "$saved"
"$folder/unins000.exe" "${silent[@]}"
is_gone() { [ ! -e "$folder" ] && [ ! -e "$shortcut" ]; }
wait_for is_gone
test -d "$saved"
