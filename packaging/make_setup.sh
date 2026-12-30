#!/bin/bash
# Makes the Windows installer with Inno Setup: packaging/make_setup.sh DIST OUTPUT.exe
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$root/src/openfpvassistant/__init__.py")
folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
python - "$root/src/openfpvassistant/web/icon.png" "$folder/icon.ico" <<'PY'
import sys

from PIL import Image

Image.open(sys.argv[1]).save(sys.argv[2])
PY

# Git's shell would turn options that start with a slash into paths.
MSYS_NO_PATHCONV=1 "$(cygpath -u 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe')" /Qp \
  "/DVersion=$version" "/DNumericVersion=${version%%-*}" "/DIcon=$(cygpath -w "$folder/icon.ico")" \
  "/DDist=$(cygpath -aw "$1")" "/DOutputFolder=$(cygpath -aw "$(dirname "$2")")" \
  "/DOutputName=$(basename "$2" .exe)" "$(cygpath -w "$root/packaging/setup.iss")"
