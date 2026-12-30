# Run from the main folder: pyinstaller packaging/app.spec
import os
import sys

from PyInstaller.utils.hooks import collect_all

NAME = "OpenFpvAssistant"
VERSION = os.environ.get("VERSION", "0.1.0")
root = os.path.dirname(SPECPATH)
icon = os.path.join(root, "src", "openfpvassistant", "web", "icon.png")
# libusb itself is a data file there.
datas, binaries, hidden = collect_all("libusb_package")
datas.append((os.path.join(root, "src", "openfpvassistant", "web"), "openfpvassistant/web"))

analysis = Analysis(
    [os.path.join(SPECPATH, "app.py")], pathex=[os.path.join(root, "src")],
    datas=datas, binaries=binaries, hiddenimports=[*hidden, "usb.backend.libusb1"], excludes=["pytest", "tkinter"],
)
exe = EXE(
    PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name=NAME, console=False,
    icon=None if sys.platform.startswith("linux") else icon,
    target_arch="arm64" if sys.platform == "darwin" else None,
)
folder = COLLECT(exe, analysis.binaries, analysis.datas, name=NAME)
if sys.platform == "darwin":
    BUNDLE(
        folder, name=f"{NAME}.app", icon=icon, bundle_identifier="com.tfourj.openfpvassistant", version=VERSION,
        info_plist={"NSHighResolutionCapable": True},
    )
