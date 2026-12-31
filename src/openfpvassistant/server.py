"""The app window: a page served only to this computer, with a small JSON API behind it."""

import contextlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from collections import deque
from dataclasses import asdict
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import unquote

from . import __version__, about, account, activation, assistant, connected, firmware, known, log, login
from . import releases as app_releases
from . import outgoing, signing, simulator, udev, update, windriver, zadig
from .activator import Activator, BlockReader
from .cache import Cache, files_size
from .device import MODULES, NO_PACKAGE, Device, DeviceError, use_connected
from .settings import CHECKS, Settings
from .simulator import SimulatedServer
from .transport import TransportError, list_connected, usb_access

EXPECTED = (
    firmware.FirmwareError, signing.SigningError, account.AccountError, login.LoginError,
    DeviceError, TransportError, update.UpdateError, assistant.AssistantError,
    app_releases.ReleaseError, zadig.ZadigError, udev.AccessError, outgoing.RequestError, OSError,
)
DEMO_PORTS = [{"name": "demo", "kind": "usb", "product": 0x1020}]
MAX_BODY = 16 * 1024
# DJI's installer has 567 MB.
MAX_UPLOAD = 2 * 1024 ** 3
# States of a download that has not ended.
ACTIVE = ("waiting", "running", "stopping")
# Opens a folder, and what the button for it says.
FILE_MANAGERS = {"darwin": ("open", "Show in Finder"), "win32": ("explorer", "Show in Explorer")}
OTHER_FILE_MANAGER = ("xdg-open", "Show in folder")
# The page asks for these again and again while something runs.
POLLED = (
    "/api/device/ports", "/api/assistant", "/api/downloads", "/api/activation", "/api/activation/reading",
    "/api/update",
)


class Stopped(Exception):
    """The user cancelled a download."""


class Speed:
    """Measures how fast a download is, over the last few seconds."""

    WINDOW = 5

    def __init__(self):
        self._samples = deque()

    def add(self, done):
        now = time.monotonic()
        if self._samples and done < self._samples[-1][1]:
            # It started over.
            self._samples.clear()
        if not self._samples or now - self._samples[-1][0] >= 0.2:
            self._samples.append((now, done))

    def value(self):
        """Return the bytes per second, or None while that cannot be told yet."""
        now = time.monotonic()
        while len(self._samples) > 1 and self._samples[1][0] < now - self.WINDOW:
            self._samples.popleft()
        if not self._samples or now - self._samples[0][0] < 1:
            return None
        (start, before), (_, after) = self._samples[0], self._samples[-1]
        return int((after - before) / (now - start))


class App:
    def __init__(self, folder, service=None, demo=False, cache_folder=None, settings_file=None):
        self.folder = os.path.abspath(os.path.expanduser(folder))
        self.service = service
        self.demo = bool(demo)
        self._cache = Cache(cache_folder)
        self._settings = Settings(settings_file, app_releases.is_beta(f"v{__version__}"))
        windriver.choose(self._settings.get()["driver"])
        outgoing.choose(self._settings.get())
        self._usb = threading.Lock()
        self._zadig = threading.Lock()
        self._allowing = threading.Lock()
        self._lock = threading.Lock()
        self._queue = []
        # Of the running downloads, by their id.
        self._speeds = {}
        # The port the user chose, until it is gone.
        self._port = None
        self._found = None
        self._activation = {"state": "idle"}
        self._reading = None
        self._install = {"state": "idle"}
        self._cancelled = False
        self._answered = threading.Event()
        self._files = {"state": "idle"}
        self._ready = False
        self._demo_signed_in = None
        # demo can name the product to pretend.
        self._demo_device = simulator.make_demo(demo if isinstance(demo, str) else "zv300")

    def device(self):
        with self._usb:
            if self.demo:
                found = "demo", connected.read(Device(self._demo_device))
            else:
                if self._port and self._port not in [port["name"] for port in list_connected()]:
                    self._port = None
                found = use_connected(Device, lambda device: (device.port, connected.read(device)), self._port)
        port, (info, release, rollback) = found or (None, (None, None, None))
        updates = bool(info and info.serial) and (self.demo or info.product in update.REAL_PRODUCTS)
        tried = self.demo or bool(info and info.product in update.TRIED_PRODUCTS)
        device = asdict(info) | {"release": release, "rollback": rollback} if info else None
        activates = bool(info and info.product in activation.PRODUCT_TYPES)
        return {
            "device": device, "port": port, "demo": self.demo, "updates": updates, "tried": tried,
            "activates": activates,
        }

    def choose_device(self, values):
        """Read only the device on this port from now on, or any without one."""
        port = values.get("port")
        if port is not None and port not in [found["name"] for found in self.ports()["ports"]]:
            raise DeviceError("this device is not connected anymore, or it is in use")
        self._port = port
        result = None
        try:
            result = self.device()
            return result
        finally:
            # One that does not answer must not keep others from being found.
            if not result or not result["device"]:
                self._port = None

    def ports(self):
        """Return what is plugged in, or that the USB connection is in use."""
        if not self._usb.acquire(blocking=False):
            return {"busy": True, "ports": []}
        try:
            return {"busy": False, "ports": DEMO_PORTS if self.demo else list_connected()}
        except TransportError:
            # Reading the device tells what is wrong.
            return {"busy": False, "ports": []}
        finally:
            self._usb.release()

    def usb_access(self):
        """Say whether the system lets the app open devices, or None where nothing is needed."""
        return usb_access([] if self.demo else self.ports()["ports"])

    def allow_usb(self):
        """Add the udev rule on Linux. The system asks the user first."""
        if not udev.is_needed():
            raise udev.AccessError("only Linux needs this")
        if not self._allowing.acquire(blocking=False):
            raise udev.AccessError("the system is already asking for permission")
        try:
            udev.allow(_outside_environment())
        finally:
            self._allowing.release()
        log.add("app", "the udev rule was added")
        return self.usb_access()

    def files(self):
        """Say whether the files from DJI Assistant 2 are there, and how getting them goes."""
        with self._lock:
            files = dict(self._files)
            service = self.service
        if not self._ready and files["state"] != "running":
            self._ready = assistant.is_ready(self.service)
        sources = {signing.DEFAULT_SERVICE: "installed", assistant.saved_service(): "saved"}
        return files | {"ready": self._ready, "source": sources.get(service, "chosen")}

    def _begin_files(self):
        with self._lock:
            if self._files["state"] == "running":
                raise assistant.AssistantError("the files are already being read")
            self._files = {"state": "running", "size": 0, "cancelled": False}

    def _end_files(self, get):
        """Run get, which returns the path of the saved DJIService."""
        result = {"state": "failed"}
        try:
            self.service = get()
            result = {"state": "done"}
        except Stopped:
            result = {"state": "idle"}
        except EXPECTED as e:
            log.add("error", str(e))
            result["error"] = str(e)
        finally:
            with self._lock:
                self._files = result

    def download_files(self):
        def progress(size):
            with self._lock:
                self._files["size"] = size
                if self._files["cancelled"]:
                    raise Stopped()

        self._begin_files()
        get = partial(assistant.download, progress)
        threading.Thread(target=self._end_files, args=(get,), daemon=True).start()
        return self.files()

    def cancel_files(self):
        with self._lock:
            if self._files["state"] == "running":
                self._files["cancelled"] = True
        return self.files()

    def take_files(self, more):
        """Take the files from an installer the page sends."""
        self._begin_files()
        self._end_files(lambda: assistant.save(assistant.read_installer(more)))
        return self.files()

    def account(self):
        """Say whether a user ID is available and where it came from, without the ID itself."""
        if self.demo:
            sources = ["app"] if self._demo_signed_in else []
            names = {"app": self._demo_signed_in} if sources else {}
            return {"source": sources[0] if sources else None, "available": sources, "names": names}
        try:
            source = account.current_user_id(self.service)[1]
        except (account.AccountError, signing.SigningError):
            source = None
        available = account.available(self.service)
        names = {name: text for name, text in account.names().items() if name in available}
        return {"source": source, "available": available, "names": names}

    def use_account(self, source):
        if not self.demo:
            account.use(source, self.service)
        with self._lock:
            # The device was checked for the other account.
            self._found = None
        return self.account()

    def sign_in(self, values):
        name, password, solved = values.get("account"), values.get("password"), values.get("captcha")
        if not isinstance(name, str) or not isinstance(password, str):
            raise login.LoginError("enter an email address and a password")
        if solved is not None and not isinstance(solved, str):
            raise login.LoginError("the captcha result is not valid")
        if self.demo:
            # The demo contacts nobody and only keeps the shortened name until it ends.
            self._demo_signed_in = account.shorten(name)
        else:
            try:
                account.sign_in(name, password, self.service, solved)
            except login.CaptchaNeeded as e:
                # The page keeps the password while the user solves it, then sends both.
                return {"captcha": e.site_key}
        return self.account()

    def sign_out(self):
        if self.demo:
            self._demo_signed_in = None
        else:
            account.sign_out()
        return self.account()

    def releases(self, product, again=False):
        """Return DJI's list with the known and saved versions. listed is None if DJI's list could not be read."""
        error = checked = None
        try:
            releases, checked = self._cache.releases(product, signing.read_signing_value(self.service), again)
        except (firmware.FirmwareError, signing.SigningError) as e:
            # A new check that failed leaves the list that is shown.
            if again:
                raise
            log.add("error", str(e))
            releases, error = [], str(e)
        listed = {release.version for release in releases}
        merged = known.merge(product, releases, firmware.find_downloads(self.folder, product))
        values = [asdict(r) | {"listed": None if error else r.version in listed} for r in merged]
        return {"releases": values, "checked": checked, "error": error}

    def installed(self, product, version):
        """Say which release the device's firmware module belongs to."""
        firmware.check_version(version)
        if product not in MODULES:
            raise firmware.FirmwareError(f"the firmware module of {product} is not known")
        if release := known.find_version(product, version):
            return {"before": release, "after": None, "exact": True}
        address = MODULES[product].firmware
        name = f"{address.kind:02d}{address.index:02d}"
        value = signing.read_signing_value(self.service)

        def part_version(release):
            if part := known.MODULES.get(product, {}).get(release):
                return part
            module = self._cache.config(product, release, value).modules.get(name)
            if module is None:
                raise firmware.FirmwareError(f"{release} does not list module {name}")
            return module.version

        releases = known.merge(product, self._cache.releases(product, value)[0])
        before, after, exact = firmware.find_release(releases, version, part_version)
        return {"before": before, "after": after, "exact": exact}

    def downloads(self, product):
        """Return the downloaded versions, whether each one is complete, and their anti-rollback levels."""
        show = FILE_MANAGERS.get(sys.platform, OTHER_FILE_MANAGER)[1]
        versions = firmware.find_downloads(self.folder, product)
        return {"versions": versions, "levels": firmware.read_levels(self.folder, product, versions), "show": show}

    def show_download(self, product, version):
        folder = firmware.version_folder(self.folder, product, version)
        if not os.path.isdir(folder):
            raise firmware.FirmwareError(f"{version} is not downloaded")
        _open_outside(folder)
        return {}

    def show_firmware_folder(self):
        os.makedirs(self.folder, exist_ok=True)
        _open_outside(self.folder)
        return {}

    def storage(self):
        """Return how much the app has saved, in bytes."""
        versions = firmware.find_files(self.folder)
        saved = os.path.dirname(assistant.saved_service())
        parent = self.folder
        while not os.path.isdir(parent):
            parent = os.path.dirname(parent)
        return {
            "firmware": sum(map(files_size, versions.values())), "versions": len(versions),
            "assistant": files_size(os.path.join(saved, os.path.basename(name)) for name in assistant.FILES),
            "cache": self._cache.size(), "logs": files_size(log.files()),
            "zadig": files_size(zadig.files()),
            "free": shutil.disk_usage(parent).free, "folder": self.folder,
            "show": FILE_MANAGERS.get(sys.platform, OTHER_FILE_MANAGER)[1],
        }

    def clear_storage(self, kind):
        if kind == "cache":
            self._cache.clear()
        elif kind == "zadig":
            with self._zadig:
                zadig.remove()
        else:
            log.remove_files()
        return self.storage()

    def settings(self):
        values = self._settings.get()
        test = about.is_test()
        # A test build does not look for updates on its own. The saved choice stays for other builds.
        return values | {"updates": values["updates"] and not test, "test": test}

    def set_option(self, name, value):
        self._settings.set(name, value == "on")
        outgoing.choose(self._settings.get())
        if name == "choose" and value == "off":
            self._port = None
        return self.settings()

    def set_request(self, name, values):
        """Save the user agent or proxy for all web requests. An empty one removes the choice."""
        value = values.get("value")
        if not isinstance(value, str):
            raise outgoing.RequestError("the request is not valid")
        self._settings.set(name, CHECKS[name](value))
        outgoing.choose(self._settings.get())
        return self.settings()

    def choose_driver(self, name):
        self._settings.set("driver", name)
        windriver.choose(name)
        return self.usb_access()

    def zadig(self):
        return {"saved": zadig.saved()}

    def check_zadig(self):
        return {"newer": zadig.check()}

    def download_zadig(self):
        with self._zadig:
            zadig.download()
        return self.zadig()

    def open_zadig(self):
        with self._zadig:
            zadig.open_saved()
        return {}

    def skip_release(self, tag):
        app_releases.page(tag)
        self._settings.set("skipped", tag)
        return self.settings()

    def check_release(self):
        """Look for a newer version of this app."""
        return {"version": app_releases.check(self._settings.get()["beta"])}

    def open_release(self, tag):
        _open_outside(app_releases.page(tag))
        return {}

    def remove_download(self, product, version):
        folder = firmware.version_folder(self.folder, product, version)
        with self._lock:
            if self._updating() or self._find_active(product, version):
                raise firmware.FirmwareError("wait for the running download or update first")
            firmware.remove(folder)
            self._forget(product, version)
        return self.downloads(product)

    def import_firmware(self, files, read):
        """Save a version from files the page sends."""
        @contextlib.contextmanager
        def claim(product, version):
            with self._lock:
                if self._updating() or self._find_active(product, version):
                    raise firmware.FirmwareError("wait for the running download or update first")
                yield

        product, version = firmware.import_version(self.folder, files, read, update.REAL_PRODUCTS, claim)
        log.add("app", f"{product} {version} imported and verified")
        return {"product": product, "version": version}

    def queue(self):
        with self._lock:
            return {"downloads": [self._describe(job) for job in self._queue]}

    def _describe(self, job):
        speed = self._speeds.get(job["id"])
        return job | {"speed": speed.value() if speed else None}

    def _find_active(self, product=None, version=None):
        """Return the downloads that are waiting or running, of one version or of all."""
        return [
            job for job in self._queue
            if job["state"] in ACTIVE and (product is None or (job["product"], job["version"]) == (product, version))
        ]

    def _forget(self, product, version):
        self._queue = [job for job in self._queue if (job["product"], job["version"]) != (product, version)]

    def start_download(self, product, version, again=False):
        """Add a version to the queue. The settings tell how many are downloaded at once."""
        folder = firmware.version_folder(self.folder, product, version)
        with self._lock:
            if self._updating():
                raise firmware.FirmwareError("wait for the running update first")
            if self._find_active(product, version):
                raise firmware.FirmwareError(f"{version} is already in the queue")
            self._forget(product, version)
            self._queue.append({
                "id": secrets.token_urlsafe(8), "product": product, "version": version, "folder": folder,
                "again": again, "state": "waiting", "done": 0, "total": 0,
            })
            self._start_waiting()
        return self.queue()

    def cancel_download(self, key):
        with self._lock:
            for job in self._find_active():
                if job["id"] == key:
                    job["state"] = "stopped" if job["state"] == "waiting" else "stopping"
        return self.queue()

    def clear_downloads(self):
        """Forget the downloads that have ended. Their files stay."""
        with self._lock:
            self._queue = self._find_active()
        return self.queue()

    def choose_downloads(self, count):
        """Change how many are downloaded at once. Those that run already are not stopped."""
        self._settings.set("downloads", int(count))
        with self._lock:
            self._start_waiting()
        return self.settings()

    def _start_waiting(self):
        """Start as many downloads as may run at once, the oldest first. The lock has to be held."""
        waiting = [job for job in self._queue if job["state"] == "waiting"]
        running = len(self._find_active()) - len(waiting)
        for job in waiting[:max(0, self._settings.get()["downloads"] - running)]:
            job["state"] = "running"
            self._speeds[job["id"]] = Speed()
            threading.Thread(target=self._run_download, args=(job,), daemon=True).start()

    def _run_download(self, job):
        result = self._download(job)
        with self._lock:
            job.update(result)
            del self._speeds[job["id"]]
            self._start_waiting()

    def _download(self, job):
        version = job["version"]
        speed = self._speeds[job["id"]]

        def progress(done, total):
            with self._lock:
                if job["state"] == "stopping":
                    raise Stopped("stopped")
                job.update(done=done, total=total)
                speed.add(done)

        try:
            value = signing.read_signing_value(self.service)
            firmware.download(job["product"], version, value, job["folder"], progress, job["again"])
        except Stopped:
            log.add("app", f"download of {version} stopped")
            return {"state": "stopped"}
        except EXPECTED as e:
            log.add("error", f"{version}: {e}")
            return {"state": "failed", "error": str(e)}
        except Exception as e:
            log.add("error", type(e).__name__ + "\n" + "".join(traceback.format_tb(e.__traceback__)))
            return {"state": "failed", "error": "the download stopped unexpectedly"}
        log.add("app", f"{version} saved and verified in {job['folder']}")
        return {"state": "done"}

    def _updating(self):
        return self._install["state"] in ("running", "confirm")

    def installation(self):
        with self._lock:
            return dict(self._install)

    def start_installation(self, values):
        """Download a version if needed and send it to the device, then wait for confirm_installation."""
        product, version, serial = (values.get(name) for name in ("product", "version", "serial"))
        if not all(isinstance(value, str) and value for value in (product, version, serial)):
            raise update.UpdateError("choose a device and a version first")
        firmware.check_product(product)
        firmware.check_version(version)
        if not self.demo and product not in update.REAL_PRODUCTS:
            raise update.UpdateError(f"updates are not supported on {product} yet")
        with self._lock:
            if self._updating() or self._find_active():
                raise update.UpdateError("wait for the running downloads or update first")
            self._cancelled = False
            self._answered.clear()
            self._install = {
                "state": "running", "phase": "download", "product": product, "version": version, "percent": None,
            }
        threading.Thread(target=self._run_installation, args=(product, version, serial), daemon=True).start()
        return self.installation()

    def confirm_installation(self, values):
        with self._lock:
            if self._install["state"] != "confirm" or values.get("id") != self._install["id"]:
                raise update.UpdateError("nothing is waiting to be installed")
            self._install.update(state="running", phase="install", percent=None)
            del self._install["id"]
        self._answered.set()
        return self.installation()

    def cancel_installation(self):
        with self._lock:
            if self._install.get("phase") == "install" or not self._updating():
                raise update.UpdateError("there is nothing to cancel, or the installation has already started")
            self._cancelled = True
            self._install.update(state="running", step="Stopping", percent=None)
            self._install.pop("id", None)
        self._answered.set()
        return self.installation()

    def _ask_to_install(self, warning):
        with self._lock:
            if not self._cancelled:
                self._install.update(state="confirm", id=secrets.token_urlsafe(16), percent=None, warning=warning)
        self._answered.wait()
        with self._lock:
            return self._install["phase"] == "install" and not self._cancelled

    def _run_installation(self, product, version, serial):
        shown = None

        def progress(step, percent):
            nonlocal shown
            if step != shown:
                shown = step
                log.add("app", step)
            with self._lock:
                # Once the user agreed to install, stopping here would only lose sight of the device.
                if self._cancelled and self._install["phase"] != "install":
                    raise update.UpdateError("stopped")
                self._install.update(step=step, percent=percent)

        def downloaded(done, total):
            progress("Downloading", done * 100 // total if total else None)

        def send(folder):
            with self._lock:
                self._install.update(phase="send", percent=None)
            progress("Checking the files", None)
            package = update.load_package(folder)
            with self._usb:
                if self.demo:
                    installer = update.Installer(self._demo_device, reconnect=lambda: iter([self._demo_device]))
                    installer.install(package, serial, progress, self._ask_to_install)
                else:
                    connected.install(package, serial, progress, self._ask_to_install)

        result = {"state": "failed", "error": "the update stopped unexpectedly"}
        try:
            if self.demo:
                with tempfile.TemporaryDirectory() as folder:
                    simulator.write_version(folder, product)
                    send(folder)
            else:
                folder = firmware.version_folder(self.folder, product, version)
                progress("Checking the files", None)
                # DJI is not asked for a version that is saved, since it may have removed it.
                if not firmware.is_verified(folder, product, version):
                    firmware.download(product, version, signing.read_signing_value(self.service), folder, downloaded)
                send(folder)
            result = {"state": "done"}
        except EXPECTED as e:
            result["error"] = str(e)
        finally:
            failed = "error" in result
            log.add("error" if failed else "app", result.get("error", "the device reports the update is done"))
            with self._lock:
                started = self._install["phase"] == "install"
                self._install = result | {"product": product, "version": version, "started": started}

    def activation(self):
        with self._lock:
            return dict(self._activation)

    def busy(self):
        """Whether an activation or installation is running, which must not be cut off."""
        with self._lock:
            installing = self._install["state"] == "running" and self._install["phase"] == "install"
            return installing or self._activation["state"] == "running"

    def reading(self):
        with self._lock:
            return {"step": self._reading}

    def check_activation(self):
        """Read what an activation would send. The returned id allows one start."""
        def progress(step):
            with self._lock:
                self._reading = step

        progress("Waiting for the USB connection")
        with self._usb:
            if not self.demo:
                found = connected.find(self.service, progress, self._port)
            elif self._demo_signed_in:
                info, package = connected.check(BlockReader(self._demo_device), progress)
                found = connected.Found(info, package, "app", "demo-user", b"")
            else:
                raise account.AccountError("sign in first")
        key = secrets.token_urlsafe(16)
        with self._lock:
            self._found = key, found
        return {
            "id": key, "product": found.info.product, "serial_end": found.info.serial[-4:],
            "package": None if found.package == NO_PACKAGE else found.package, "source": found.source,
            "tried": self.demo or found.info.product in activation.TRIED_PRODUCTS,
        }

    def start_activation(self, values):
        with self._lock:
            if self._activation["state"] == "running":
                raise DeviceError("an activation is already running")
            if not self._found or values.get("id") != self._found[0]:
                raise DeviceError("check the device again first")
            found, self._found = self._found[1], None
            self._activation = {"state": "running", "step": "Starting"}
        # Not a daemon, so closing the app cannot stop it between two blocks.
        threading.Thread(target=self._activate, args=(found,)).start()
        return self.activation()

    def _activate(self, found):
        def progress(step):
            log.add("app", step)
            with self._lock:
                self._activation["step"] = step

        result = {"state": "failed", "error": "the activation stopped unexpectedly"}
        try:
            with self._usb:
                if self.demo:
                    self._demo_device.ask()
                    Activator(self._demo_device, SimulatedServer()).activate(found.user_id, progress)
                else:
                    connected.activate(found, progress)
            result = {"state": "done"}
        except EXPECTED as e:
            result["error"] = str(e)
        finally:
            log.add("error" if "error" in result else "app", result.get("error", "the device is activated"))
            with self._lock:
                self._activation = result


def _outside_environment():
    """Return the environment for programs that are not part of the app."""
    environment = dict(os.environ)
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        # They must not load the libraries that came with a packaged app.
        environment.pop("LD_LIBRARY_PATH", None)
        if original := environment.get("LD_LIBRARY_PATH_ORIG"):
            environment["LD_LIBRARY_PATH"] = original
    return environment


def _open_outside(target):
    """Open a folder in the file manager or an address in the browser."""
    if sys.platform == "win32" and target.startswith("https://"):
        webbrowser.open(target)
        return
    command = FILE_MANAGERS.get(sys.platform, OTHER_FILE_MANAGER)[0]
    # Explorer reports a failure even when it worked, so the result is not checked.
    subprocess.Popen([command, target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=_outside_environment())


def make_server(app, port=0):
    token = secrets.token_urlsafe(24)
    file = resources.files(__package__).joinpath("web/index.html")
    if not file.is_file():
        raise SystemExit("the page is not built yet, run npm ci and npm run build in the ui folder")
    page = file.read_bytes().replace(b"{{version}}", about.label().encode())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "connect-src 'self'; frame-src https://account.djicdn.com; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, value):
            self._send(status, json.dumps(value).encode())

        def _allowed(self):
            # Other websites can reach a local port, so check the host and a secret only our page has.
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return False
            sent = self.headers.get("X-Token", "")
            return hmac.compare_digest(sent.encode(), token.encode())

        def do_GET(self):
            if self.path == "/":
                self._send(200, page, "text/html; charset=utf-8")
                return
            self._answer({
                r"/api/device": app.device,
                r"/api/device/ports": app.ports,
                r"/api/device/access": app.usb_access,
                r"/api/downloads": app.queue,
                r"/api/logs/([0-9]{1,15})": lambda after: {"entries": log.entries(int(after)), "file": log.saved_to()},
                r"/api/settings": app.settings,
                r"/api/storage": app.storage,
                r"/api/zadig": app.zadig,
                r"/api/release": app.check_release,
                r"/api/assistant": app.files,
                r"/api/account": app.account,
                r"/api/activation": app.activation,
                r"/api/update": app.installation,
                r"/api/activation/reading": app.reading,
                r"/api/firmware/([a-z0-9_-]+)": app.releases,
                r"/api/firmware/([a-z0-9_-]+)/downloads": app.downloads,
                r"/api/firmware/([a-z0-9_-]+)/installed/([0-9.]+)": app.installed,
            })

        def do_POST(self):
            self._answer({
                r"/api/logs/clear": lambda: log.clear() or {},
                r"/api/downloads/clear": app.clear_downloads,
                r"/api/downloads/cancel/([A-Za-z0-9_-]+)": app.cancel_download,
                r"/api/firmware/([a-z0-9_-]+)/check": lambda product: app.releases(product, again=True),
                r"/api/firmware/([a-z0-9_-]+)/download/([0-9.]+)": app.start_download,
                r"/api/firmware/([a-z0-9_-]+)/download-again/([0-9.]+)":
                    lambda product, version: app.start_download(product, version, again=True),
                r"/api/firmware/([a-z0-9_-]+)/show/([0-9.]+)": app.show_download,
                r"/api/firmware/([a-z0-9_-]+)/remove/([0-9.]+)": app.remove_download,
                r"/api/device/choose": lambda: app.choose_device(self._body()),
                r"/api/device/access/allow": app.allow_usb,
                r"/api/settings/(find|choose|updates|beta|new_device_id)/(on|off)": app.set_option,
                r"/api/settings/(user_agent|proxy)": lambda name: app.set_request(name, self._body()),
                r"/api/settings/driver/(auto|winusb|dji)": app.choose_driver,
                r"/api/settings/downloads/([1-4])": app.choose_downloads,
                r"/api/zadig/check": app.check_zadig,
                r"/api/zadig/download": app.download_zadig,
                r"/api/zadig/open": app.open_zadig,
                r"/api/storage/clear/(cache|logs|zadig)": app.clear_storage,
                r"/api/storage/show": app.show_firmware_folder,
                r"/api/release/skip/(v[0-9a-z.-]+)": app.skip_release,
                r"/api/release/open/(v[0-9a-z.-]+)": app.open_release,
                r"/api/assistant/download": app.download_files,
                r"/api/assistant/cancel": app.cancel_files,
                r"/api/assistant/installer": lambda: self._take(app.take_files),
                r"/api/firmware-import": lambda: self._take(partial(app.import_firmware, self._sent_files())),
                r"/api/account/sign-in": lambda: app.sign_in(self._body()),
                r"/api/account/sign-out": app.sign_out,
                r"/api/account/use/(app|assistant)": app.use_account,
                r"/api/activation/check": app.check_activation,
                r"/api/activation/start": lambda: app.start_activation(self._body()),
                r"/api/update/start": lambda: app.start_installation(self._body()),
                r"/api/update/install": lambda: app.confirm_installation(self._body()),
                r"/api/update/cancel": app.cancel_installation,
            })

        def _sent_files(self):
            """Return the name and size of each file in the body, which has them one after another."""
            try:
                files = json.loads(unquote(self.headers.get("X-Files", "")))
                files = [(name, size) for name, size in files]
            except (ValueError, TypeError):
                files = []
            if not all(isinstance(name, str) and type(size) is int and size >= 0 for name, size in files):
                files = []
            return files

        def _take(self, use):
            """Pass use a function that reads what the page sends."""
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or int(length) > MAX_UPLOAD:
                raise assistant.AssistantError("the file is too large")
            left = int(length)

            def more(size=assistant.CHUNK):
                nonlocal left
                data = self.rfile.read(min(left, size))
                left -= len(data)
                return data

            try:
                return use(more)
            finally:
                # The page only gets the answer once everything it sends was read.
                while more():
                    pass

        def _body(self):
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or int(length) > MAX_BODY:
                raise login.LoginError("the request is too long")
            try:
                values = json.loads(self.rfile.read(int(length)))
            except ValueError:
                values = None
            if not isinstance(values, dict):
                raise login.LoginError("the request is not valid")
            return values

        def _answer(self, routes):
            if not self._allowed():
                self._json(403, {"error": "open the app from the link it printed"})
                return
            for pattern, action in routes.items():
                if match := re.fullmatch(pattern, self.path):
                    if self.path not in POLLED and not self.path.startswith("/api/logs/"):
                        log.add("app", f"{self.command} {self.path}")
                    try:
                        status, result = 200, action(*match.groups())
                    except EXPECTED as e:
                        log.add("error", str(e))
                        status, result = 502, {"error": str(e)}
                    except Exception as e:
                        # Without the message, which could repeat something that was sent.
                        log.add("error", type(e).__name__ + "\n" + "".join(traceback.format_tb(e.__traceback__)))
                        status, result = 500, {"error": "something unexpected went wrong, see Logs"}
                    self._json(status, result)
                    return
            self._json(404, {"error": "not found"})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    # The part after # stays in the browser, so the token is not sent in the page request.
    return server, f"http://127.0.0.1:{server.server_address[1]}/#{token}"
