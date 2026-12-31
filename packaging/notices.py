"""Collects the licences of everything a build contains into one file."""

import importlib.metadata as metadata
import json
import os
import re
import subprocess
import sys
import sysconfig

from packaging.requirements import Requirement

TEXTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "licenses")
LICENSE_FILE = re.compile(r"(licen[sc]e|copying|notice)[^/]*$", re.IGNORECASE)
# Only their names are in the installed packages.
MISSING = {"pyserial": "pyserial.txt", "proxy-tools": "proxy-tools.txt"}
# From npm, everything else there is only used to build the page.
PAGE = ("react", "react-dom", "scheduler")
LIBUSB = """libusb is under the GNU Lesser General Public License 2.1 or later, printed below. It is a separate library
file in this app and can be replaced. Its source is at https://github.com/libusb/libusb/releases"""
QT = """Qt {version} and PySide6 are used under the GNU Lesser General Public License 3, printed below with the GNU
General Public License 3 it refers to. They are separate library files in this app and can be replaced. Their source
is at https://download.qt.io/official_releases/ and the licences of the parts inside Qt, such as Chromium, are listed
at https://doc.qt.io/qt-6/licenses-used-in-qt.html"""


def _read(*path):
    with open(os.path.join(*path), encoding="utf-8", errors="replace") as f:
        return f.read().strip()


def _page_texts(root):
    """Return the licences of what is built into the page."""
    texts = {}
    for name in PAGE:
        folder = os.path.join(root, "ui", "node_modules", name)
        version = json.loads(_read(folder, "package.json"))["version"]
        texts[f"{name} {version}"] = _read(folder, "LICENSE")
    return texts


def _normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _packages(names):
    """Return the named packages and all they need."""
    found, left = {}, list(names)
    while left:
        wanted = Requirement(left.pop())
        name = _normal(wanted.name)
        if name in found:
            continue
        try:
            found[name] = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            # Not every system needs every package.
            continue
        for text in found[name].requires or []:
            marker = Requirement(text).marker
            if marker is None or any(marker.evaluate({"extra": extra}) for extra in wanted.extras or [""]):
                left.append(text)
    return found


def _package_text(name, package):
    files = [f for f in package.files or [] if LICENSE_FILE.search(str(f)) and ".dist-info" in str(f)]
    if files:
        return "\n\n".join(_read(package.locate_file(f)) for f in files)
    if name in MISSING:
        return _read(TEXTS, MISSING[name])
    # Some of these come without the text they share.
    if name.startswith("pyobjc-") and name != "pyobjc-framework-cocoa":
        return _package_text("pyobjc-framework-cocoa", metadata.distribution("pyobjc-framework-cocoa"))
    info = package.metadata
    return f"License: {info.get('License-Expression') or info.get('License') or 'see its website'}"


def _system_texts(binaries):
    """Return the licences of libraries taken from a Debian or Ubuntu system."""
    texts = {}
    for path in binaries:
        if not path.startswith(("/usr/lib/", "/lib/")):
            continue
        path = os.path.realpath(path)
        for option in (path, path.removeprefix("/usr")):
            reply = subprocess.run(["dpkg", "-S", option], capture_output=True, text=True)
            if reply.returncode == 0:
                package = reply.stdout.split(":")[0]
                texts[f"{package} (from the build system)"] = _read("/usr/share/doc", package, "copyright")
                break
        else:
            raise SystemExit(f"no licence found for {path}")
    return texts


def collect(root, binaries=()):
    qt = "[pyside6]" if sys.platform.startswith("linux") else ""
    packages = _packages(["openfpvassistant", f"pywebview{qt}", "certifi", "pyinstaller"])
    packages.pop("openfpvassistant")
    python = [os.path.join(sysconfig.get_path("stdlib"), "LICENSE.txt"), os.path.join(sys.base_prefix, "LICENSE.txt")]
    parts = {
        "OpenFpvAssistant": _read(root, "LICENSE"),
        "libusb": f"{LIBUSB}\n\n{_read(TEXTS, 'LGPL-2.1.txt')}",
        "Python": _read(next(path for path in python if os.path.exists(path))),
    }
    if "pyside6" in packages:
        about = QT.format(version=packages["pyside6"].version)
        parts["Qt"] = "\n\n".join([about, _read(TEXTS, "LGPL-3.0.txt"), _read(TEXTS, "GPL-3.0.txt")])
    if sys.platform == "win32":
        parts["Microsoft WebView2"] = _read(TEXTS, "webview2.txt")
    for name, package in sorted(packages.items()):
        parts[f"{package.metadata['Name']} {package.version}"] = _package_text(name, package)
    parts |= _page_texts(root)
    parts |= dict(sorted(_system_texts(binaries).items()))
    line = "=" * 80
    return "\n\n".join(f"{line}\n{name}\n{line}\n\n{text}" for name, text in parts.items()) + "\n"
