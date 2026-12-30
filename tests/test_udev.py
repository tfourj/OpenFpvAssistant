import errno
import json
import shlex

import pytest
import usb.core

from openfpvassistant import server, transport, udev


@pytest.fixture
def rules(tmp_path, monkeypatch):
    monkeypatch.setattr(udev.sys, "platform", "linux")
    monkeypatch.setattr(udev, "FOLDERS", (str(tmp_path), str(tmp_path / "missing")))
    return tmp_path / "70-test.rules"


def test_not_needed_elsewhere(monkeypatch):
    monkeypatch.setattr(udev.sys, "platform", "darwin")
    assert udev.status(["usb:1:7"]) is None


@pytest.mark.parametrize("text, found", [
    ("\n".join(udev.RULES), True),
    ('SUBSYSTEM=="usb", ATTR{idVendor}=="2CA3", MODE="0666"', True),
    (f"# {udev.RULES[0]}", False),
    ('SUBSYSTEM=="net", ATTRS{idVendor}=="2ca3", RUN+="/usr/sbin/ip link set dev $name up"', False),
    ('SUBSYSTEM=="usb", ATTR{idVendor}=="1234", TAG+="uaccess"', False),
])
def test_finds_the_rule(rules, text, found):
    rules.write_text(text)
    assert udev.has_rule() is found


@pytest.mark.parametrize("names, rule, access, state", [
    ([], False, False, "missing"),
    ([], True, False, "ready"),
    (["usb:1:7"], False, False, "missing"),
    (["usb:1:7"], True, False, "reconnect"),
    # Access can also come from somewhere else, such as running as root.
    (["usb:1:7"], False, True, "ready"),
])
def test_status(rules, monkeypatch, names, rule, access, state):
    if rule:
        rules.write_text(udev.RULES[0])
    monkeypatch.setattr(udev, "can_open", lambda name: access)
    assert udev.status(names)["state"] == state


def test_checks_the_file_of_the_port(monkeypatch):
    asked = []
    monkeypatch.setattr(udev.os, "access", lambda path, mode: asked.append(path) or True)
    assert udev.can_open("usb:1:17") and udev.can_open("/dev/ttyACM0")
    assert asked == ["/dev/bus/usb/001/017", "/dev/ttyACM0"]


def test_command_keeps_the_rules_whole():
    assert shlex.split(udev.command())[2:4] == list(udev.RULES)


@pytest.mark.parametrize("platform, message", [("linux", "udev rule"), ("darwin", "another app")])
def test_says_when_the_rule_is_missing(monkeypatch, platform, message):
    class Refused:
        idProduct = 0x0020

        def ctrl_transfer(self, *args, **values):
            raise usb.core.USBError("Access denied", errno=errno.EACCES)

        get_active_configuration = ctrl_transfer

    monkeypatch.setattr(udev.sys, "platform", platform)
    with pytest.raises(transport.TransportError, match=message):
        transport.BulkTransport(Refused())


def test_settings_page_gets_the_status(client, rules, monkeypatch):
    client.app.demo = False
    monkeypatch.setattr(server, "list_connected", lambda: [{"name": "usb:1:7", "kind": "usb", "product": 0x0020}])
    monkeypatch.setattr(udev, "can_open", lambda name: name != "usb:1:7")
    assert json.loads(client("/api/device/access")[1]) == {
        "system": "linux", "state": "missing", "command": udev.command(),
    }
    rules.write_text(udev.RULES[0])
    assert json.loads(client("/api/device/access")[1])["state"] == "reconnect"
    monkeypatch.setattr(udev.sys, "platform", "darwin")
    assert json.loads(client("/api/device/access")[1]) is None
