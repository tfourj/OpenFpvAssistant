"""Lists and downloads firmware from DJI's server and checks it against the signed config."""

import contextlib
import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from . import log, outgoing
from .signing import HOST

VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){1,3}")
LIST_PATH = "/getfile/getallfile"
CONFIG_PATH = "/getfile/download"
MODULE_PATH = "/getfile/firmware"
APP_VERSION = "da2/csm/2.1.43.0"
MAX_REPLY = 1024 * 1024
CHUNK = 1024 * 1024
# Small enough to show the progress and to stop soon on a slow connection.
DOWNLOAD_CHUNK = 64 * 1024
TIMEOUT = 30.0
# Seconds before each new attempt after the connection was lost. They start over once more has arrived.
RETRY_WAITS = (1, 2, 5, 10, 20)

_claims = set()
_claims_lock = threading.Lock()


# The other request fields are left out of the logs, one of them is the signature.
LOGGED = ("product_id", "product_version", "module_id", "module_version", "filename")


class FirmwareError(Exception):
    pass


class ConnectionLost(FirmwareError):
    """Another attempt can go on where this one stopped."""


class Damaged(FirmwareError):
    """What has arrived is not the file from the config."""


@dataclass(frozen=True)
class Release:
    version: str
    date: str
    notes: str


@dataclass(frozen=True)
class Module:
    id: str
    version: str
    file: str
    size: int
    md5: str
    content_md5: str


@dataclass(frozen=True)
class Config:
    version: str
    modules: dict
    product: str = ""
    # Devices refuse versions with a lower level than theirs. None if the config does not tell.
    rollback: int | None = None


def check_product(product):
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", product):
        raise FirmwareError("the product id has unexpected characters")
    return product


def check_version(version):
    if not VERSION.fullmatch(version):
        raise FirmwareError("a version looks like 01.00.1600")
    return version


def version_key(version):
    return [int(part) if part.isdigit() else -1 for part in version.split(".")]


def _sign(signing_value, *parts):
    return hashlib.md5("".join((signing_value, *parts)).encode()).hexdigest()


@contextlib.contextmanager
def _open(path, query, headers=None):
    shown = " ".join(f"{name}={value}" for name, value in query if name in LOGGED)
    log.add("web", f"GET {HOST}{path} {shown}")
    request = urllib.request.Request(f"{HOST}{path}?{urllib.parse.urlencode(query)}", headers=headers or {})
    try:
        with outgoing.open_request(request, TIMEOUT) as response:
            log.add("web", f"reply from {path}: HTTP {response.status}")
            yield response
    except urllib.error.HTTPError as e:
        busy = e.code == 429 or e.code >= 500
        raise (ConnectionLost if busy else FirmwareError)(f"DJI's server returned HTTP {e.code}")
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
        raise ConnectionLost(f"cannot reach DJI's server: {e}")


def _fetch(path, query, headers=None):
    with _open(path, query, headers) as response:
        raw = response.read(MAX_REPLY + 1)
    if len(raw) > MAX_REPLY:
        raise FirmwareError("the reply is larger than expected")
    return raw


def parse_releases(raw):
    try:
        reply = json.loads(raw)
    except ValueError:
        raise FirmwareError("the version list is not JSON")
    if not isinstance(reply, list):
        raise FirmwareError(f"DJI's server refused the request: {json.dumps(reply)[:300]}")
    releases = []
    for item in reply:
        if not isinstance(item, dict) or not isinstance(item.get("product_version"), str):
            raise FirmwareError("the version list has an entry without a version")
        notes = item.get("release_note")
        text = notes.get("en") if isinstance(notes, dict) else ""
        releases.append(Release(item["product_version"], item.get("released_time") or "", text or ""))
    return sorted(releases, key=lambda r: version_key(r.version), reverse=True)


def fetch_releases(product, signing_value):
    query = [
        ("product_id", check_product(product)),
        ("token", ""),
        ("signature", _sign(signing_value, product)),
        ("account", ""),
        ("sub_product_type", ""),
        ("eng", "false"),
    ]
    return parse_releases(_fetch(LIST_PATH, query, {"x-app-ver": APP_VERSION}))


def parse_config(raw):
    if raw[:4] != b"IM*H" or len(raw) < 0xE0:
        raise FirmwareError("the reply is not a signed config")
    size, _, header_size, signature_size, payload_size = struct.unpack_from("<5I", raw, 8)
    start = header_size + signature_size
    if size != len(raw) or start + payload_size > len(raw):
        raise FirmwareError("the config is incomplete")
    if raw[0x2C:0x30] != b"\0" * 4:
        raise FirmwareError("the config is encrypted")
    return _parse_xml(raw[start:start + payload_size])


def parse_installed(raw):
    """Read the config a device keeps of its installed version, which may come with or without the signed header."""
    start, end = raw.find(b"<dji"), raw.find(b"</dji>")
    if not 0 <= start < end:
        raise FirmwareError("the installed config has no version")
    return _parse_xml(raw[start:end + len(b"</dji>")])


def _parse_xml(payload):
    if b"<!DOCTYPE" in payload or b"<!ENTITY" in payload:
        raise FirmwareError("the config has unexpected XML declarations")
    try:
        device = ET.fromstring(payload.rstrip(b"\0")).find("./device")
    except ET.ParseError as e:
        raise FirmwareError(f"the config is not valid XML: {e}")
    release = device.find("./firmware/release") if device is not None else None
    if release is None:
        raise FirmwareError("the config has no release")
    modules = [_parse_module(m) for m in release.iter("module")]
    rollback = release.get("antirollback", "")
    return Config(
        release.get("version", ""), {m.id: m for m in modules}, device.get("id", ""),
        int(rollback) if rollback.isdecimal() else None,
    )


def _parse_module(item):
    module = Module(
        item.get("id", ""), item.get("version", ""), (item.text or "").strip(),
        int(item.get("size", "")) if item.get("size", "").isdigit() else 0,
        item.get("md5", ""), item.get("md5_unsign", ""),
    )
    # The names become local paths, so accept plain file names only.
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.sig", module.file):
        raise FirmwareError(f"module {module.id} has an unexpected file name")
    if not (module.id and module.version and module.size and module.md5):
        raise FirmwareError(f"module {module.id} has no version, size or MD5")
    return module


def fetch_config(product, version, signing_value):
    query = [
        ("product_version", check_version(version)),
        ("product_id", check_product(product)),
        ("token", ""),
        ("device", "pc"),
        ("signature", _sign(signing_value, product, version)),
        ("account", ""),
        ("eng", "false"),
    ]
    raw = _fetch(CONFIG_PATH, query)
    config = parse_config(raw)
    if config.version != version:
        raise FirmwareError(f"asked for {version} but got {config.version}")
    return raw, config


def find_release(releases, installed, part_version):
    """Find the release an installed part belongs to, from DJI's list with the newest first.

    part_version(release) reads the same part's version in a release. It rises with every
    release, so only a few of them have to be read. Returns the releases before and after the
    part, None where the list ends, and whether the first one is an exact match.
    """
    versions = [r.version for r in reversed(releases)]
    low, high = 0, len(versions)
    while low < high:
        middle = (low + high) // 2
        found = part_version(versions[middle])
        if found == installed:
            return versions[middle], None, True
        if version_key(found) < version_key(installed):
            low = middle + 1
        else:
            high = middle
    return versions[low - 1] if low else None, versions[low] if low < len(versions) else None, False


def compare(old, new):
    """Return (module id, state) pairs, where state is same, changed, added or removed."""
    result = []
    for name in sorted(old.modules | new.modules):
        before, after = old.modules.get(name), new.modules.get(name)
        if before is None:
            state = "added"
        elif after is None:
            state = "removed"
        else:
            state = "same" if before.content_md5 == after.content_md5 else "changed"
        result.append((name, state))
    return result


def file_md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _discard(path):
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def _part_size(path):
    try:
        return os.path.getsize(path)
    except FileNotFoundError:
        return 0


def _wait(seconds, advance):
    """Wait before the next attempt. advance is called meanwhile, so the user can still cancel."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        advance(0)
        time.sleep(min(left, 0.2))


def _download_module(product, version, module, signing_value, path, advance):
    """Download a file and go on where it stopped if the connection is lost.

    What has arrived is kept for the next time, but not next to an older whole file, where nobody would continue it.
    """
    temporary = path + ".part"
    failures = furthest = 0
    restarted = False
    try:
        while True:
            start = _part_size(temporary)
            try:
                _receive(product, version, module, signing_value, temporary, advance)
                os.replace(temporary, path)
                return
            except Damaged:
                _discard(temporary)
                # The part from before may have been the damaged one.
                if not start or restarted:
                    raise
                restarted = True
                advance(-module.size)
            except ConnectionLost as e:
                if (size := _part_size(temporary)) > max(start, furthest):
                    failures, furthest = 0, size
                if failures == len(RETRY_WAITS):
                    raise
                log.add("web", f"{module.file}: {e}, trying again in {RETRY_WAITS[failures]} s")
                _wait(RETRY_WAITS[failures], advance)
                failures += 1
    finally:
        if os.path.exists(path):
            _discard(temporary)


def _receive(product, version, module, signing_value, temporary, advance):
    """Get what is missing of a file and check it."""
    received = _part_size(temporary)
    digest = hashlib.md5()
    if received:
        with open(temporary, "rb") as f:
            while chunk := f.read(CHUNK):
                digest.update(chunk)
    if received < module.size:
        query = [
            ("module_version", module.version),
            ("product_version", version),
            ("module_id", module.id),
            ("token", ""),
            ("product_id", product),
            ("filename", module.file),
            ("signature", _sign(signing_value, product, version, module.id, module.version)),
            ("account", ""),
        ]
        headers = {"Range": f"bytes={received}-"} if received else None
        with _open(MODULE_PATH, query, headers) as response:
            chunk = response.read(DOWNLOAD_CHUNK)
            if not (received and _continues(response, received, module.size)):
                # Checked before the part is replaced, since this can also be an error message.
                if chunk and chunk[:4] != b"IM*H":
                    raise FirmwareError(f"DJI's server did not send {module.file}")
                advance(-received)
                received, digest = 0, hashlib.md5()
            with open(temporary, "ab" if received else "wb") as f:
                while chunk:
                    received += len(chunk)
                    if received > module.size:
                        raise Damaged(f"{module.file} is larger than the config says")
                    digest.update(chunk)
                    f.write(chunk)
                    advance(len(chunk))
                    chunk = response.read(DOWNLOAD_CHUNK)
        if received != module.size:
            raise ConnectionLost(f"{module.file} is incomplete")
    if digest.hexdigest() != module.md5:
        raise Damaged(f"{module.file} does not match the MD5 in the config")


def _continues(response, start, size):
    """Tell if the reply goes on after the first bytes. Servers may also send the whole file again."""
    return response.status == 206 and response.headers.get("Content-Range") == f"bytes {start}-{size - 1}/{size}"


class _Claim:
    """The space that something still needs on the disk."""

    def __init__(self, left):
        self.left = left


@contextlib.contextmanager
def _claim_space(folder, needed):
    """Check that a download or import fits besides those that are running, and count it until it has ended."""
    claim = _Claim(needed)
    with _claims_lock:
        others = sum(other.left for other in _claims)
        if shutil.disk_usage(folder).free - others < needed:
            besides = " besides the other downloads" if others else ""
            raise FirmwareError(f"not enough free space, {needed:,} bytes needed{besides}")
        _claims.add(claim)
    try:
        yield claim
    finally:
        with _claims_lock:
            _claims.discard(claim)


def version_folder(parent, product, version):
    """Return where the files of a version are, or where they will be saved."""
    name = f"{check_product(product)}-{check_version(version)}"
    folder = os.path.join(parent, product, name)
    # Older versions of the app saved the versions of all products next to each other.
    old = os.path.join(parent, name)
    return old if not _firmware_files(folder) and _firmware_files(old) else folder


def is_complete(folder, product, version):
    """Tell if a version was downloaded whole. Only sizes are checked, since reading every file takes long."""
    try:
        with open(os.path.join(folder, f"{product}.cfg.sig"), "rb") as f:
            config = parse_config(f.read())
        sizes = [os.path.getsize(os.path.join(folder, module.file)) for module in config.modules.values()]
    except (OSError, FirmwareError):
        return False
    return bool(sizes) and config.version == version and sizes == [module.size for module in config.modules.values()]


def is_verified(folder, product, version):
    """Tell if a version is whole and every module matches the config, without asking DJI. This reads every file."""
    if not is_complete(folder, product, version):
        return False
    try:
        with open(os.path.join(folder, f"{product}.cfg.sig"), "rb") as f:
            config = parse_config(f.read())
        return all(file_md5(os.path.join(folder, m.file)) == m.md5 for m in config.modules.values())
    except (OSError, FirmwareError):
        return False


def _folders(parent):
    try:
        return os.listdir(parent)
    except (FileNotFoundError, NotADirectoryError):
        return []


def find_downloads(parent, product):
    """Return the downloaded versions of a product and whether each one is complete."""
    prefix = f"{check_product(product)}-"
    names = {*_folders(parent), *_folders(os.path.join(parent, product))}
    versions = {name.removeprefix(prefix) for name in names if name.startswith(prefix)}
    folders = {version: version_folder(parent, product, version) for version in versions if VERSION.fullmatch(version)}
    return {
        version: is_complete(folder, product, version) for version, folder in folders.items() if _firmware_files(folder)
    }


def read_levels(parent, product, versions):
    """Return the anti-rollback level of each downloaded version. Those whose config does not tell are left out."""
    levels = {}
    for version in versions:
        path = os.path.join(version_folder(parent, product, version), f"{product}.cfg.sig")
        with contextlib.suppress(OSError, FirmwareError), open(path, "rb") as f:
            config = parse_config(f.read())
            if config.version == version and config.rollback is not None:
                levels[version] = config.rollback
    return levels


def find_files(parent):
    """Return the paths of all downloaded files, for each folder of a version."""
    found = {}
    for name in _folders(parent):
        folder = os.path.join(parent, name)
        if VERSION.fullmatch(name.rpartition("-")[2]):
            found[folder] = _firmware_files(folder)
        else:
            for version in _folders(folder):
                product, _, number = version.rpartition("-")
                if product == name and VERSION.fullmatch(number):
                    path = os.path.join(folder, version)
                    found[path] = _firmware_files(path)
    return {folder: paths for folder, paths in found.items() if paths}


def _firmware_files(folder):
    if os.path.islink(folder) or not os.path.isdir(folder):
        return []
    paths = [os.path.join(folder, name) for name in os.listdir(folder) if name.endswith((".sig", ".sig.part"))]
    return [path for path in paths if os.path.isfile(path)]


def remove(folder):
    """Delete a downloaded version. Anything else in its folder stays."""
    for path in _firmware_files(folder):
        os.remove(path)
    # Only empty folders can be removed this way. The one of the product goes with its last version.
    with contextlib.suppress(OSError):
        os.rmdir(folder)
        parent, name = os.path.split(folder)
        if name.startswith(f"{os.path.basename(parent)}-"):
            os.rmdir(parent)


def import_version(parent, files, read, products, claim):
    """Save a version from files that arrive one after another, and return its product and version.

    files lists each name and size in the order they arrive, the config first. read(size) returns the next bytes.
    A version is only saved once every module matches the config. claim(product, version) is held meanwhile.
    """
    name, size = files[0] if files else ("", 0)
    if not name.endswith(".cfg.sig") or any(other.endswith(".cfg.sig") for other, _ in files[1:]):
        raise FirmwareError("choose all files of one version, with one that ends in .cfg.sig")
    if size > MAX_REPLY:
        raise FirmwareError(f"{name} is too large")
    raw = b"".join(_read_file(name, size, read))
    config = parse_config(raw)
    product, version = check_product(config.product), check_version(config.version)
    if product not in products:
        raise FirmwareError(f"firmware for {product} is not supported")
    modules = {module.file: module for module in config.modules.values()}
    sizes = dict(files)
    if missing := sorted(modules.keys() - sizes.keys()):
        raise FirmwareError(f"{version} also needs {', '.join(missing)}")
    if not modules or any(sizes[file] != module.size for file, module in modules.items()):
        raise FirmwareError(f"the files do not belong to {version}, or are incomplete")
    os.makedirs(parent, exist_ok=True)
    needed = sum(module.size for module in modules.values())
    with (
        _claim_space(parent, needed) as space,
        tempfile.TemporaryDirectory(prefix="import-", dir=parent) as temporary,
    ):
        for file, size in files[1:]:
            # Other files that were chosen too are only read over.
            path = os.path.join(temporary, file) if file in modules else os.devnull
            digest = hashlib.md5()
            with open(path, "wb") as f:
                for chunk in _read_file(file, size, read):
                    digest.update(chunk)
                    f.write(chunk)
                    if file in modules:
                        space.left -= len(chunk)
            if file in modules and digest.hexdigest() != modules[file].md5:
                raise FirmwareError(f"{file} is damaged or from another version")
        with open(os.path.join(temporary, f"{product}.cfg.sig"), "wb") as f:
            f.write(raw)
        folder = version_folder(parent, product, version)
        with claim(product, version):
            os.makedirs(folder, exist_ok=True)
            for file in os.listdir(temporary):
                os.replace(os.path.join(temporary, file), os.path.join(folder, file))
    return product, version


def _read_file(name, size, read):
    while size:
        chunk = read(min(size, CHUNK))
        if not chunk:
            raise FirmwareError(f"{name} did not arrive whole")
        size -= len(chunk)
        yield chunk


def download(product, version, signing_value, folder, progress=lambda done, total: None, again=False):
    """Download a version. A module is kept only when its size and MD5 match the config.

    A file that was not finished before is continued. Files that are already there are kept, unless again is set.
    Then each one is replaced once the new one is checked.
    """
    raw, config = fetch_config(product, version, signing_value)
    os.makedirs(folder, exist_ok=True)
    modules = sorted(config.modules.values(), key=lambda m: m.size)
    paths = {m.id: os.path.join(folder, m.file) for m in modules}
    ready = set()
    if not again:
        ready = {m.id for m in modules if os.path.exists(paths[m.id]) and file_md5(paths[m.id]) == m.md5}
    missing = [m for m in modules if m.id not in ready]
    for module in missing:
        if _part_size(paths[module.id] + ".part") > module.size:
            _discard(paths[module.id] + ".part")
    total = sum(m.size for m in modules)
    done = total - sum(m.size - _part_size(paths[m.id] + ".part") for m in missing)

    with _claim_space(folder, total - done) as claim:
        def advance(size):
            nonlocal done
            done += size
            claim.left = total - done
            progress(done, total)

        progress(done, total)
        with open(os.path.join(folder, f"{product}.cfg.sig"), "wb") as f:
            f.write(raw)
        for module in missing:
            _download_module(product, version, module, signing_value, paths[module.id], advance)
    return config
