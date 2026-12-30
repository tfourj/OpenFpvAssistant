"""Downloads and opens Zadig, which puts WinUSB on an interface. It runs as administrator, so its signature is checked.

Zadig is a separate program under the GPL and does not come with this app.
"""

import contextlib
import http.client
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request

from . import account, log, releases

REPO = "pbatard/libwdi"
DOWNLOADS = f"https://github.com/{REPO}/releases/download"
SIGNER = "Akeo Consulting"
FILE = re.compile(r"zadig-(\d{1,4})\.(\d{1,4})\.exe", re.ASCII)
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}", re.ASCII)
# Zadig 2.9 has 5 MB.
MAX_FILE = 64 * 1024 * 1024
TIMEOUT = 30
# Opening the saved one must not wait long for GitHub.
CHECK_TIMEOUT = 5
# Lists devices that have a driver already, and picks WinUSB.
OPTIONS = "[device]\n  list_all = true\n[driver]\n  default_driver = 0\n"
# Windows' answer when the user refuses to run it as administrator.
REFUSED = 1223
ASK_SIGNER = (
    "$s = Get-AuthenticodeSignature -LiteralPath $env:ZADIG_FILE;"
    "$s.Status; if ($s.SignerCertificate) { $s.SignerCertificate.GetNameInfo('SimpleName', $false) }"
)


class ZadigError(Exception):
    pass


def folder():
    return os.path.join(os.path.dirname(account.account_file()), "zadig")


def _version(name):
    match = FILE.fullmatch(name) if isinstance(name, str) else None
    return match and (int(match[1]), int(match[2]))


def _text(version):
    return version and f"{version[0]}.{version[1]}"


def _saved():
    """Return the versions saved here with their paths."""
    try:
        names = os.listdir(folder())
    except OSError:
        return {}
    return {_version(name): os.path.join(folder(), name) for name in names if _version(name)}


def files():
    return list(_saved().values())


def saved():
    """Return the newest saved version, or None."""
    return _text(max(_saved(), default=None))


def find_newest(found):
    """Return (version, tag, file name) of the newest Zadig. Some releases come without it."""
    known = []
    for release in found:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag, assets = release.get("tag_name"), release.get("assets")
        if not isinstance(tag, str) or not TAG.fullmatch(tag) or not isinstance(assets, list):
            continue
        names = [asset.get("name") for asset in assets if isinstance(asset, dict)]
        known += [(_version(name), tag, name) for name in names if _version(name)]
    return max(known, default=None)


def check():
    """Return the version on GitHub if it is newer than the saved one. Without an answer the saved one is used."""
    try:
        newest = find_newest(releases.fetch(REPO, CHECK_TIMEOUT))
    except releases.ReleaseError as e:
        log.add("app", f"did not look for a newer Zadig: {e}")
        return None
    current = max(_saved(), default=None)
    return _text(newest[0]) if newest and (current is None or newest[0] > current) else None


def check_signature(path):
    """Refuse a file that Windows does not trust or that somebody else signed."""
    system = os.environ.get("SystemRoot", r"C:\Windows")
    shell = os.path.join(system, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    # Modules of another PowerShell version would not load.
    environment = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"} | {"ZADIG_FILE": path}
    try:
        reply = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", ASK_SIGNER], env=environment, capture_output=True,
            text=True, timeout=60, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ZadigError(f"cannot check who signed Zadig: {type(e).__name__}") from None
    answer = [line.strip() for line in reply.stdout.splitlines() if line.strip()]
    log.add("app", f"signature of {os.path.basename(path)}: {', '.join(answer) or 'no answer'}")
    if answer != ["Valid", SIGNER]:
        raise ZadigError("the signature of Zadig is not valid, so it was not opened. Download it again")


def _fetch(address, target):
    log.add("web", f"GET {address}")
    size = 0
    try:
        with urllib.request.urlopen(address, timeout=TIMEOUT) as response:
            expected = response.headers.get("Content-Length")
            while data := response.read(256 * 1024):
                size += len(data)
                if size > MAX_FILE:
                    raise ZadigError("the file from GitHub is too large")
                target.write(data)
    except urllib.error.HTTPError as e:
        e.close()
        raise ZadigError(f"GitHub returned HTTP {e.code}") from None
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as e:
        raise ZadigError(f"cannot reach GitHub: {e}") from None
    if expected and expected != str(size):
        raise ZadigError("the download stopped early, try again")


def download():
    """Save the newest Zadig. Older ones are removed once it has arrived and its signature is valid."""
    newest = find_newest(releases.fetch(REPO))
    if newest is None:
        raise ZadigError("no Zadig was found on GitHub")
    _, tag, name = newest
    os.makedirs(os.path.dirname(folder()), mode=0o700, exist_ok=True)
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(folder())) as draft:
        path = os.path.join(draft, name)
        with open(path, "wb") as f:
            _fetch(f"{DOWNLOADS}/{tag}/{name}", f)
        check_signature(path)
        try:
            os.replace(path, os.path.join(folder(), name))
        except PermissionError:
            raise ZadigError("close Zadig first") from None
    for old in files():
        if os.path.basename(old) != name:
            # It may still be open, then the next download removes it.
            with contextlib.suppress(OSError):
                os.remove(old)


def open_saved():
    """Start the newest saved version. Windows asks the user first."""
    found = _saved()
    if not found:
        raise ZadigError("download Zadig first")
    path = found[max(found)]
    check_signature(path)
    # Zadig reads its options from the folder it is started in.
    with open(os.path.join(folder(), "zadig.ini"), "w", encoding="ascii") as f:
        f.write(OPTIONS)
    try:
        os.startfile(path, cwd=folder())
    except OSError as e:
        if getattr(e, "winerror", None) == REFUSED:
            raise ZadigError("Windows was not allowed to open Zadig") from None
        raise


def remove():
    for path in files():
        try:
            os.remove(path)
        except PermissionError:
            raise ZadigError("close Zadig first") from None
    with contextlib.suppress(OSError):
        os.remove(os.path.join(folder(), "zadig.ini"))
