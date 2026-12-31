import argparse
import getpass
import json
import os
import sys
import tempfile
import traceback
import webbrowser
from dataclasses import asdict

from . import about, account, activation, assistant, connected, firmware, log, outgoing
from . import signing, simulator, update, window
from .activator import Activator, BlockReader
from .device import NO_PACKAGE, DeviceError, listen_connected, read_connected, use_connected
from .server import EXPECTED, App, make_server
from .settings import Settings
from .simulator import SimulatedServer


def run_app(args):
    # A demo leaves the saved settings alone.
    settings_file = None if args.demo else account.settings_file()
    app = App(args.folder, args.service, args.demo, account.cache_folder(), settings_file)
    server, url = make_server(app, args.port)
    try:
        if not args.browser and not args.no_browser:
            try:
                window.show(server, url, app.busy)
                return
            except window.WindowError as e:
                print(f"{e}, using the browser instead", file=sys.stderr)
        print(f"Open {url}\nPress Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def run_info(args):
    info = read_connected()
    if info is None:
        raise firmware.FirmwareError("no DJI device is connected")
    if args.json:
        print(json.dumps(asdict(info), indent=2))
        return
    activated = {True: "yes", False: "no", None: "unknown"}[info.activated]
    print(f"Product: {info.product}\nBoard: {info.board}\nFirmware: {info.firmware or 'unknown'}")
    print(f"Loader: {info.loader or 'unknown'}\nActivated: {activated}")


def describe_block(packet, info, user_id, now):
    """Say where known values are in a block, without showing them or the rest."""
    text = f"{packet.sender.kind:#04x}:{packet.sender.index}, flags {packet.flags:#04x}, {len(packet.payload)} bytes"
    known = {
        "serial number": (info.serial or "unknown").encode(),
        "user ID": user_id.encode(),
        "time": now.to_bytes(4, "little"),
    }
    for name, value in known.items():
        at = packet.payload.find(value)
        text += f", {name} at {at}" if at >= 0 else f", no {name}"
    return text


def run_blocks(args):
    user_id = account.current_user_id(args.service)[0]

    def read(device):
        info, now, blocks = device.read_blocks(user_id, print)
        return info, now, blocks, device.unknown, device.info().activated

    result = use_connected(BlockReader, read)
    if result is None:
        raise DeviceError("no DJI device is connected")
    info, now, blocks, unknown, activated = result
    print(f"Blocks: {len(blocks)}")
    for module, packet in blocks.items():
        print(f"Module {module:#04x}: {describe_block(packet, info, user_id, now)}")
    for packet in unknown:
        print(f"Unknown, action {packet.payload[:1].hex()}: {describe_block(packet, info, user_id, now)}")
    print(f"Activated: { {True: 'yes', False: 'no', None: 'unknown'}[activated] }\nNothing was sent to DJI")


def run_sign_in(args):
    name = input("DJI account email: ")
    account.sign_in(name, getpass.getpass("Password: "), args.service)
    print("Signed in, only the user ID and a shortened email were saved")


def run_sign_out(args):
    account.sign_out()
    print("Signed out here, DJI Assistant 2 keeps its own sign in")


def run_real_activation(args):
    print("Reading the device")
    found = connected.find(args.service)
    release = found.package
    if release == NO_PACKAGE:
        release = f"not reported, DJI gets {release} like from Assistant"
    print(f"Product: {found.info.product}\nFirmware: {release}\nSerial number: ends in {found.info.serial[-4:]}")
    source = "signed in here" if found.source == "app" else "from DJI Assistant 2"
    name = account.names().get(found.source)
    print(f"Account: {f'{name}, {source}' if name else source}\n")
    print("This sends the serial number, firmware version and your user ID to DJI and links")
    print("the device to that account. It probably cannot be undone.")
    if found.info.product not in activation.TRIED_PRODUCTS:
        print("Nobody has tried an activation with this app on this device yet.")
    if input("Type activate to go on: ").strip() != "activate":
        print("Stopped, nothing was sent to DJI")
        return
    connected.activate(found, print)
    print("The device reports that it is activated")


def run_activate(args):
    if args.blocks:
        run_blocks(args)
        return
    if args.check:
        signing.read_activation_key(args.service)
        source = account.current_user_id(args.service)[1]
        place = "this app" if source == "app" else "DJI Assistant 2"
        print(f"Signing key: found\nUser ID: found, from {place}\nNothing was sent")
        return
    if not args.demo:
        run_real_activation(args)
        return
    pretend = simulator.make_demo(args.demo)
    info = Activator(pretend, SimulatedServer()).activate("demo-user", print)
    print(f"The pretend {info.product} is activated, nothing was sent to a device or to DJI")


def update_progress():
    shown = None

    def progress(text, percent):
        nonlocal shown
        line = text if percent is None else f"{text}: {percent}%"
        if line != shown:
            shown = line
            print(line, flush=True)

    return progress


def run_real_update(folder):
    print("Checking the files")
    package = update.load_package(os.path.expanduser(folder))
    info = read_connected()
    if info is None:
        raise DeviceError("no DJI device is connected")
    if not info.serial:
        raise DeviceError("the device did not tell its serial number")
    print(f"Product: {info.product}\nFirmware: {info.firmware or 'unknown'}\nSerial number: ends in {info.serial[-4:]}")
    print(f"New version: {package.version} for {package.product}, {package.size / 1e6:.0f} MB\n")
    if info.product not in update.TRIED_PRODUCTS:
        print("Nobody has tried an update with this app on this device yet.")
    print("The files are sent first and nothing is installed yet. Use a full battery and keep the computer awake.")
    if input("Type send to go on: ").strip() != "send":
        print("Stopped, nothing was sent")
        return

    def confirm(warning):
        print("\nAll files arrived, nothing is installed yet.")
        print("If the installation fails, the device should still start its old version. Update at your own risk.")
        if warning:
            print(warning)
        print("Once it is done, going back may not be possible. The device restarts during the installation.")
        return input("Type install to go on: ").strip() == "install"

    connected.install(package, info.serial, update_progress(), confirm)
    print("The device reports that the update is done")


def run_update(args):
    if not args.demo:
        run_real_update(args.version_folder)
        return
    pretend = simulator.make_demo(args.demo, activated=True)
    pretend.restart_after = 2
    with tempfile.TemporaryDirectory() as folder:
        simulator.write_version(folder, args.demo)
        package = update.load_package(folder)
        update.Installer(pretend, reconnect=lambda: iter([pretend])).install(package, progress=update_progress())
    print(f"The pretend {package.product} is updated, nothing was sent to a device or to DJI")


def describe_push(packet, serial):
    """Describe a pushed packet without showing the nonce, serial number or block contents."""
    text = f"{packet.sender.kind:#04x}:{packet.sender.index} to {packet.receiver.kind:#04x}:{packet.receiver.index}"
    text += f", flags {packet.flags:#04x}, {len(packet.payload)} bytes"
    if (packet.command_set, packet.command) != (0, 0x32) or not packet.payload:
        return text
    text += f", action {packet.payload[0]:#04x}"
    try:
        request = activation.parse_request(packet.payload)
    except ValueError:
        return text
    same = "matches" if serial and request.serial == serial.encode() else "does not match"
    empty = "empty" if not any(request.nonce) else "set"
    return f"{text}, activation request, nonce {empty}, serial number {same}"


def run_listen(args):
    result = listen_connected(args.seconds)
    if result is None:
        raise DeviceError("no DJI device is connected")
    info, pushed = result
    activated = {True: "yes", False: "no", None: "unknown"}[info.activated]
    print(f"Product: {info.product}\nFirmware: {info.firmware or 'unknown'}\nActivated: {activated}")
    lines = {}
    for packet in pushed:
        line = f"{packet.command_set:#04x} {packet.command:#04x}: {describe_push(packet, info.serial)}"
        lines[line] = lines.get(line, 0) + 1
    print(f"Packets the device sent on its own: {len(pushed)}")
    for line, count in lines.items():
        print(f"{count} x {line}")


def run_list(args):
    for release in firmware.fetch_releases(args.product, signing.read_signing_value(args.service)):
        print(f"{release.version}  {release.date}")


def run_compare(args):
    value = signing.read_signing_value(args.service)
    old = firmware.fetch_config(args.product, args.old, value)[1]
    new = firmware.fetch_config(args.product, args.new, value)[1]
    for name, state in firmware.compare(old, new):
        print(f"{name}  {state}")


def run_download(args):
    folder = firmware.version_folder(os.path.expanduser(args.folder), args.product, args.version)
    shown = -1

    def progress(done, total):
        nonlocal shown
        percent = done * 100 // total
        if percent // 10 != shown:
            shown = percent // 10
            print(f"{percent}%", flush=True)

    firmware.download(args.product, args.version, signing.read_signing_value(args.service), folder, progress)
    print(f"Saved in {folder}, size and MD5 match the config")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="openfpvassistant")
    parser.add_argument("--version", action="version", version=f"OpenFpvAssistant {about.label()}")
    parser.add_argument("--service", help=f"path to Assistant's macOS DJIService, or set {signing.SERVICE_VARIABLE}")
    commands = parser.add_subparsers(dest="command")

    def add_demo(command, product, text):
        """Add --demo, which can name the device to pretend."""
        products = sorted(simulator.DEMO_MODULES)
        help_text = f"{text}, {', '.join(products)} ({product} if left out)"
        command.add_argument("--demo", nargs="?", const=product, choices=products, help=help_text)

    def add(name, action, text):
        command = commands.add_parser(name, help=text)
        command.set_defaults(action=action)
        return command

    app = add("app", run_app, "open the app window (default)")
    info = add("info", run_info, "show the connected device")
    info.add_argument("--json", action="store_true", help="also includes the serial number")
    add("sign-in", run_sign_in, "sign in to your DJI account")
    add("sign-out", run_sign_out, "forget the user ID saved by sign-in")
    listen = add("listen", run_listen, "show what the device sends on its own, answering nothing")
    listen.add_argument("--seconds", type=int, default=30)
    activate = add("activate", run_activate, "activate a connected device after you confirm")
    choice = activate.add_mutually_exclusive_group()
    add_demo(choice, "zv300", "use a pretend device and a pretend server")
    choice.add_argument("--check", action="store_true", help="only check that the key and user ID can be read")
    choice.add_argument("--blocks", action="store_true", help="send a connected device your user ID, then stop")
    install = add("update", run_update, "install a downloaded version on a connected device after you confirm")
    source = install.add_mutually_exclusive_group(required=True)
    source.add_argument("version_folder", nargs="?", metavar="folder", help="folder of a downloaded version")
    add_demo(source, "zv902", "install made-up firmware on a pretend device")
    versions = add("list", run_list, "list firmware versions")
    changes = add("compare", run_compare, "show which modules differ between two versions")
    changes.add_argument("old", type=firmware.check_version)
    changes.add_argument("new", type=firmware.check_version)
    fetch = add("download", run_download, "download and check a version")
    fetch.add_argument("version", type=firmware.check_version)
    for command in (versions, changes, fetch):
        command.add_argument("--product", default="zv902", type=firmware.check_product)
    for command in (app, fetch):
        command.add_argument("--folder", default=account.firmware_folder(), help="where downloads go")
    app.add_argument("--port", type=int, default=0)
    app.add_argument("--browser", action="store_true", help="open in the browser instead of a window")
    app.add_argument("--no-browser", action="store_true", help="only print the link")
    add_demo(app, "zv300", "show a pretend device instead of a real one")

    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args([*argv, "app"])
    args.service = assistant.find_service(args.service)
    if not getattr(args, "demo", False):
        log.save_to(account.log_file())
    log.add("app", f"started {args.command}")
    outgoing.choose(Settings(account.settings_file()).get())
    try:
        args.action(args)
    except EXPECTED as e:
        log.add("error", str(e))
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        # Without the message, which could hold something private.
        log.add("error", type(e).__name__ + "\n" + "".join(traceback.format_tb(e.__traceback__)))
        raise
    return 0
