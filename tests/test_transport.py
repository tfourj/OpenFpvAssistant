from types import SimpleNamespace

import pytest
import usb.util

from opendjiassistant.transport import BulkTransport, TransportError


def open_device(monkeypatch, product, endpoints):
    claimed = []
    interface = [SimpleNamespace(bEndpointAddress=e) for e in endpoints]
    monkeypatch.setattr(usb.util, "find_descriptor", lambda c, **match: interface)
    monkeypatch.setattr(usb.util, "claim_interface", lambda d, number: claimed.append(number))
    device = SimpleNamespace(idProduct=product, get_active_configuration=lambda: None)
    return claimed, lambda: BulkTransport(device)


@pytest.mark.parametrize("product, endpoints, number", [(0x0020, (0x85, 4), 4), (0x1022, (0x82, 1), 2)])
def test_claims_the_control_interface(monkeypatch, product, endpoints, number):
    claimed, open_transport = open_device(monkeypatch, product, endpoints)
    open_transport()
    assert claimed == [number]


def test_leaves_unknown_interfaces_alone(monkeypatch):
    claimed, open_transport = open_device(monkeypatch, 0x0020, (0x81, 1))
    with pytest.raises(TransportError, match="no known control interface"):
        open_transport()
    assert claimed == []
