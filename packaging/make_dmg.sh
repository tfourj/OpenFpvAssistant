#!/bin/bash
# Puts the built app in a disk image: packaging/make_dmg.sh DIST OUTPUT.dmg
set -euo pipefail

folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
cp -R "$1/OpenFpvAssistant.app" "$folder/"
cp "$1/OpenFpvAssistant/THIRD-PARTY-LICENSES.txt" "$folder/"
ln -s /Applications "$folder/Applications"
hdiutil create -volname OpenFpvAssistant -srcfolder "$folder" -format UDZO -ov "$2"
