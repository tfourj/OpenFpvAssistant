# Run from the main folder: pyinstaller packaging/app.spec
import os
import re
import shutil
import subprocess
import sys

from PyInstaller.utils.hooks import collect_all

sys.path.insert(0, SPECPATH)
import notices  # noqa: E402
import windows_icon  # noqa: E402

NAME = "OpenFpvAssistant"
root = os.path.dirname(SPECPATH)
with open(os.path.join(root, "src", "openfpvassistant", "__init__.py")) as f:
    VERSION = re.search('__version__ = "(.+)"', f.read())[1]
# Shown in the app.
commit = os.path.join(workpath, "commit.txt")
os.makedirs(workpath, exist_ok=True)
with open(commit, "w") as f:
    subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], stdout=f, check=True)
# Apps from GitHub without a version tag are for testing.
test_build = os.path.join(workpath, "test-build.txt")
is_test = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REF_TYPE") != "tag"
if is_test:
    open(test_build, "w").close()
icon = os.path.join(root, "src", "openfpvassistant", "web", "icon.png")
if sys.platform == "win32":
    icon = os.path.join(workpath, "icon.ico")
    windows_icon.make(icon)
# libusb itself is a data file there.
datas, binaries, hidden = collect_all("libusb_package")
datas.append((os.path.join(root, "src", "openfpvassistant", "web"), "openfpvassistant/web"))
datas.append((commit, "openfpvassistant"))
if is_test:
    datas.append((test_build, "openfpvassistant"))

analysis = Analysis(
    [os.path.join(SPECPATH, "app.py")], pathex=[os.path.join(root, "src")],
    datas=datas, binaries=binaries, hiddenimports=[*hidden, "usb.backend.libusb1"], excludes=["pytest", "tkinter"],
)
licenses = os.path.join(workpath, "THIRD-PARTY-LICENSES.txt")
with open(licenses, "w", encoding="utf-8") as f:
    f.write(notices.collect(root, [source for _, source, _ in analysis.binaries]))
analysis.datas.append((os.path.basename(licenses), licenses, "DATA"))
exe = EXE(
    PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name=NAME, console=False,
    icon=None if sys.platform.startswith("linux") else icon,
    target_arch="arm64" if sys.platform == "darwin" else None,
)
folder = COLLECT(exe, analysis.binaries, analysis.datas, name=NAME)
# Also beside the app, where people find it.
shutil.copy(licenses, os.path.join(DISTPATH, NAME))
if sys.platform == "darwin":
    BUNDLE(
        folder, name=f"{NAME}.app", icon=icon, bundle_identifier="com.tfourj.openfpvassistant", version=VERSION,
        info_plist={"NSHighResolutionCapable": True},
    )
