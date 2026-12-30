"""settings.json holds the rules, the macros and every switch: a save never costs what it couldn't read."""

import errno
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from g502hub import settings


@pytest.fixture(autouse=True)
def path(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PATH", tmp_path / "g502-hub" / "settings.json")
    return settings.PATH


@contextmanager
def unreadable(monkeypatch, number):
    """While in here, no file can be read, though they can be written: too many are open, say."""
    def refuse(self, *args, **kw):
        raise OSError(number, "not now")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", refuse)
        yield


def test_a_save_keeps_the_rest(path):
    settings.update(rules=[1], osd=False)  # the first one makes the file
    settings.update(osd=True)
    assert json.loads(path.read_text()) == {"rules": [1], "osd": True}


@pytest.mark.parametrize("number", [errno.EMFILE, errno.EIO, errno.EACCES])
def test_a_file_that_cant_be_read_isnt_saved_over(path, monkeypatch, number):
    settings.update(rules=[1], macros=[2])
    with unreadable(monkeypatch, number):
        assert settings.load() == {}  # the app goes on with the defaults
        with pytest.raises(OSError):
            settings.update(osd=False)
    assert settings.load() == {"rules": [1], "macros": [2]} and list(path.parent.iterdir()) == [path]
    settings.update(osd=False)  # once it can be read again, so can it be saved
    assert settings.load() == {"rules": [1], "macros": [2], "osd": False}


@pytest.mark.parametrize("damaged", [b"", b'{"rules": [', b"[1]", b"\xff\xfe"])
def test_a_damaged_file_is_replaced(path, damaged):
    path.parent.mkdir()
    path.write_bytes(damaged)
    assert settings.load() == {}
    settings.update(osd=False)
    assert settings.load() == {"osd": False}


def test_a_profile_switch_that_cant_be_saved_still_works_and_says_so(monkeypatch):
    pytest.importorskip("PySide6")
    from g502hub.gui.state import MouseState
    said = []
    settings.update(rules=[1], computer_profile="c0000001")
    state = SimpleNamespace(tr=lambda text: text, status=SimpleNamespace(emit=lambda *what: said.append(what)))
    with unreadable(monkeypatch, errno.EMFILE):
        MouseState._remember_computer(state, "c0000002")
    assert said == [("error", "Saving failed: [Errno 24] not now")]
    assert settings.load() == {"rules": [1], "computer_profile": "c0000001"}
