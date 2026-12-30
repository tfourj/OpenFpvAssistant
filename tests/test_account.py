import plistlib

import pytest

from openfpvassistant import account, aes, cli, signing
from openfpvassistant.account import AccountError
from openfpvassistant.signing import SigningError

KEY = b"0123456789abcdefghijklmnopqrstuv"
# "1234567890123456789" encrypted with openssl, laid out like Assistant's settings.
STORED = "0fd7fa55a0a99b12477cf253345dfc1ff8a45103cd594821e4e18ef69077a0bc2519453e01e45a9ef7f760dcb44b6dfc"


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(signing, "read_strings", lambda path, symbol: [b"x" * 32, KEY])

    def write(**values):
        path = tmp_path / "Accounts.plist"
        path.write_bytes(plistlib.dumps({"login_status": True, "user_id": STORED} | values))
        return str(path)

    return write


def test_aes_example():
    # FIPS 197, appendix C.3.
    encrypted = bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")
    assert aes.decrypt(bytes(range(32)), encrypted).hex() == "00112233445566778899aabbccddeeff"


@pytest.mark.parametrize("key, data", [(b"short", b"\0" * 16), (KEY, b"\0" * 15)])
def test_aes_refuses_other_sizes(key, data):
    with pytest.raises(ValueError):
        aes.decrypt(key, data)


def test_reads_the_user_id(settings):
    assert account.read_user_id(settings=settings()) == "1234567890123456789"


@pytest.mark.parametrize("values", [{"login_status": False}, {"user_id": ""}, {"user_id": 5}])
def test_not_signed_in(settings, values):
    with pytest.raises(AccountError, match="not signed in"):
        account.read_user_id(settings=settings(**values))


@pytest.mark.parametrize("name, short", [
    ("pilot@example.com", "pi•••@example.com"), ("bob@example.com", "b•••@example.com"), ("13800000000", "13•••"),
])
def test_names_are_shortened(settings, name, short):
    assert account.names(settings(email=name)) == {"assistant": short}


@pytest.mark.parametrize("values", [{}, {"email": ""}, {"email": 5}])
def test_settings_without_an_email(settings, values):
    assert account.names(settings(**values)) == {}


def test_no_settings(tmp_path):
    with pytest.raises(AccountError, match="no DJI account"):
        account.read_user_id(settings=str(tmp_path / "missing"))


@pytest.mark.parametrize("stored", ["zz", "00" * 15, "00" * 16, "00" * 48, STORED[32:] + STORED[:32]])
def test_unknown_layout_does_not_show_the_value(settings, stored):
    with pytest.raises(AccountError, match="unknown layout") as error:
        account.read_user_id(settings=settings(user_id=stored))
    assert error.value.__suppress_context__


@pytest.mark.parametrize("strings", [[], [KEY], [KEY, b"short"]])
def test_other_assistant_version(settings, monkeypatch, strings):
    path = settings()
    monkeypatch.setattr(signing, "read_strings", lambda *args: strings)
    with pytest.raises(SigningError, match="not supported"):
        account.read_user_id(settings=path)


@pytest.mark.parametrize("folder", ["", "DJIServices"])
def test_finds_the_activation_library(tmp_path, monkeypatch, folder):
    library = tmp_path / folder / signing.ACTIVATION_LIBRARY
    library.parent.mkdir(exist_ok=True)
    library.touch()
    asked = []
    monkeypatch.setattr(signing, "read_strings", lambda *args: asked.append(args) or [KEY])
    assert signing.read_activation_key(str(tmp_path / "DJIService")) == KEY
    assert asked == [(str(library), signing.ACTIVATION)]


@pytest.mark.parametrize("strings", [[], [KEY, KEY], [b"https://active.dji.com"]])
def test_refuses_an_unexpected_activation_key(monkeypatch, strings):
    monkeypatch.setattr(signing, "read_strings", lambda *args: strings)
    with pytest.raises(SigningError):
        signing.read_activation_key("DJIService")


def test_refuses_other_files(tmp_path):
    (tmp_path / "DJIService").write_bytes(b"MZ" + b"\0" * 100)
    with pytest.raises(SigningError, match="macOS"):
        signing.read_signing_value(str(tmp_path / "DJIService"))


def test_check_command_shows_no_values(monkeypatch, capsys):
    monkeypatch.setattr(signing, "read_activation_key", lambda path: KEY)
    monkeypatch.setattr(account, "read_user_id", lambda path: "1234567890123456789")
    assert cli.main(["activate", "--check"]) == 0
    out = capsys.readouterr().out
    assert "User ID: found" in out and "123456789" not in out
