import re

import pytest

from openfpvassistant import __version__, about, cli


@pytest.mark.parametrize("text, expected", [
    ("0123456789abcdef0123456789abcdef01234567\n", "0123456"), ("<script>", None), ("", None), ("é", None),
])
def test_packaged_commit(text, expected, monkeypatch, tmp_path):
    (tmp_path / "commit.txt").write_text(text, encoding="utf-8")
    monkeypatch.setattr(about, "FILE", str(tmp_path / "commit.txt"))
    assert about.commit() == expected
    assert about.label() == (f"v{__version__} · {expected}" if expected else f"v{__version__}")


def test_no_commit_without_git(monkeypatch, tmp_path):
    monkeypatch.setattr(about, "FOLDER", str(tmp_path))
    assert about.commit() is None
    monkeypatch.setenv("PATH", str(tmp_path))
    assert about.commit() is None


def test_page_and_command_show_the_version(client, monkeypatch, capsys):
    page = client("/")[1]
    page = page.decode() if isinstance(page, bytes) else page
    assert re.search(rf'id="version"[^>]*>v{re.escape(__version__)}', page)
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.startswith(f"OpenFpvAssistant v{__version__}")
