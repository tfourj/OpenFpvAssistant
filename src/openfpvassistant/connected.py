"""Activates or updates a connected device, in both cases only after the user agrees."""

import os
from dataclasses import dataclass, field

from . import account, signing, update
from .activation_server import DJI, ActivationServer
from .activator import Activator, BlockReader
from .device import MODULES, DeviceError, DeviceInfo, reopen_connected, use_connected


@dataclass(frozen=True)
class Found:
    info: DeviceInfo
    package: str
    source: str
    user_id: str = field(repr=False)
    key: bytes = field(repr=False)


def read(device):
    """Return the info of a device, its installed release and anti-rollback level, None if it does not tell."""
    info = device.info()
    config = device.installed(info.product) if info.product in MODULES else None
    if config is None or config.product != info.product:
        return info, None, None
    address = MODULES[info.product].firmware
    module = config.modules.get(f"{address.kind:02d}{address.index:02d}")
    # An update without a config, as on an Air Unit, may leave the old one behind.
    release = config.version if module and module.version == info.firmware else None
    return info, release, config.rollback


def check(device, progress=lambda text: None):
    """Return the info and release of a device that can be activated."""
    progress("Reading the serial number and activation status")
    info = device.check()
    if not info.serial:
        raise DeviceError("cannot read the serial number")
    return info, device.package(info.product, progress)


def find(service=None, progress=lambda text: None, port=None):
    """Collect everything an activation needs. This sends nothing to DJI and changes nothing."""
    progress("Reading your account")
    key = signing.read_activation_key(service)
    user_id, source = account.current_user_id(service)
    result = use_connected(BlockReader, lambda device: check(device, progress), port)
    if result is None:
        raise DeviceError("no DJI device is connected")
    return Found(*result, source, user_id, key)


def activate(found, progress):
    """Activate exactly the device that was found."""
    saved = account.reply_file()
    server = ActivationServer(DJI, found.key)
    accepted = False

    def keep(reply):
        nonlocal accepted
        account.write_private(saved, reply)
        accepted = True

    def run(device):
        return device.activate(found.user_id, progress, found.info.serial, found.package, keep)

    try:
        info = use_connected(lambda transport: Activator(transport, server), run)
    except DeviceError as e:
        if accepted:
            raise DeviceError(f"{e}. DJI had accepted the request, its reply is kept in {saved}")
        raise
    if info is None:
        raise DeviceError("the device was disconnected, nothing was sent to DJI")
    os.remove(saved)
    return info


def install(package, serial, progress, confirm):
    """Update the device with this serial number. confirm is asked before anything is installed."""
    def run(installer):
        installer.install(package, serial, progress, confirm)
        return True

    if use_connected(lambda transport: update.Installer(transport, reconnect=reopen_connected), run) is None:
        raise DeviceError("the device is not connected anymore")
