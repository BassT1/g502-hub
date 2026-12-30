from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
from g502hub.gui import system  # noqa: E402


def test_embedded_udev_rule_matches_the_repository_file():
    assert system.UDEV_RULE == (Path(__file__).parent.parent / "udev/70-g502-hub.rules").read_text()


def test_the_rule_covers_every_mouse_and_receiver():
    from g502hub import device
    for pid in (*device.MODELS, *device.RECEIVERS):
        assert (f'ATTRS{{idProduct}}=="{pid:04x}"' in system.UDEV_RULE
                or f'KERNELS=="0003:046D:{pid:04X}.*"' in system.UDEV_RULE), hex(pid)


def test_udev_rule_status(tmp_path, monkeypatch):
    etc, lib = tmp_path / "etc.rules", tmp_path / "lib.rules"
    monkeypatch.setattr(system, "UDEV_RULE_PATH", str(etc))
    monkeypatch.setattr(system, "PACKAGED_RULE_PATH", str(lib))
    assert system.udev_rule_status() == "missing"
    etc.write_text("# an earlier version\n")
    assert system.udev_rule_status() == "old"
    lib.write_text(system.UDEV_RULE)
    assert system.udev_rule_status() == "current"


def test_autostart_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "AUTOSTART", tmp_path / "autostart" / "g502-hub.desktop")
    system.set_autostart(True)
    text = system.AUTOSTART.read_text()
    assert "Exec=" in text and "--tray" in text and "g502hub.gui" in text
    system.set_autostart(False)
    assert not system.autostart_enabled()


class FakeBus:
    """A session bus that only notes what it is asked to send."""

    def __init__(self, connected=True, sends=True):
        self.connected, self.sends, self.sent = connected, sends, []

    def isConnected(self):
        return self.connected

    def callWithCallback(self, message, receiver, answered, failed, timeout):
        self.sent.append(SimpleNamespace(to=(message.service(), message.path(), message.interface(), message.member()),
                                         arguments=message.arguments(), receiver=receiver, answered=answered,
                                         failed=failed, timeout=timeout))
        return self.sends


@pytest.fixture
def bus(monkeypatch):
    """Never the real session bus: a click on a window of the real desktop would be asked for."""
    from PySide6 import QtDBus
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    fake = FakeBus()
    monkeypatch.setattr(QtDBus.QDBusConnection, "sessionBus", staticmethod(lambda: fake))
    yield fake
    system._picking.clear()


def test_clicking_a_window_asks_kwin_and_comes_back_later(bus):
    from PySide6.QtCore import QTimer
    got = []
    assert system.pick_window(lambda info, error: got.append((info, error))) is None
    assert got == [] and len(bus.sent) == 1  # asked, and not waited for
    call = bus.sent[0]
    assert call.to == ("org.kde.KWin", "/KWin", "org.kde.KWin", "queryWindowInfo") and call.arguments == []
    assert call.timeout == system.PICK_WINDOW_TIMEOUT_MS >= 60_000  # the user needs time to click
    # Qt finds the two slots by these names: they have to be there, with these types
    meta = call.receiver.metaObject()
    assert call.answered == "1answered(QVariantMap)" and meta.indexOfSlot("answered(QVariantMap)") >= 0
    assert call.failed == "1failed(QDBusError,QDBusMessage)" and meta.indexOfSlot("failed(QDBusError,QDBusMessage)") >= 0
    late = call.receiver.findChild(QTimer)
    assert late.isActive() and late.isSingleShot() and late.interval() > call.timeout  # should Qt never answer
    call.receiver.answered({"resourceClass": "Org.KDE.Dolphin", "desktopFile": "org.kde.dolphin", "pid": 4242})
    assert got == [({"resourceClass": "Org.KDE.Dolphin", "desktopFile": "org.kde.dolphin", "pid": 4242}, None)]
    call.receiver.failed(SimpleNamespace(name=lambda: "org.freedesktop.DBus.Error.NoReply", message=lambda: "late"))
    call.receiver.finish(None, "no answer")
    assert len(got) == 1 and not system._picking  # one answer for one question


@pytest.mark.parametrize("name, message, error", [
    ("org.kde.KWin.Error.UserCancel", "User cancelled the query", system.CANCELLED),
    ("org.kde.KWin.Error.InvalidWindow", "Tried to query information about an unmanaged window",
     "org.kde.KWin.Error.InvalidWindow: Tried to query information about an unmanaged window"),
    ("org.freedesktop.DBus.Error.ServiceUnknown", "The name org.kde.KWin was not provided",
     "org.freedesktop.DBus.Error.ServiceUnknown: The name org.kde.KWin was not provided"),
    ("org.freedesktop.DBus.Error.NoReply", "Did not receive a reply.",
     "org.freedesktop.DBus.Error.NoReply: Did not receive a reply."),
])
def test_a_window_that_wasnt_clicked_is_an_error_not_an_exception(bus, name, message, error):
    from PySide6.QtDBus import QDBusError, QDBusMessage
    got = []
    system.pick_window(lambda info, error: got.append((info, error)), timeout_ms=1000)
    reply = QDBusMessage.createError(name, message)
    bus.sent[0].receiver.failed(QDBusError(reply), reply)  # as Qt hands them over
    assert got == [(None, error)] and not system._picking


def test_without_a_bus_or_kwin_clicking_a_window_fails_quietly(bus, monkeypatch):
    from PySide6 import QtDBus
    got = []
    bus.connected = False
    assert system.pick_window(lambda info, error: got.append((info, error))) is None
    assert got == [(None, "no session bus")] and bus.sent == []
    bus.connected, bus.sends = True, False
    system.pick_window(lambda info, error: got.append((info, error)))
    assert got[1] == (None, "the question couldn't be sent")

    def broken():
        raise RuntimeError("no QtDBus here")
    monkeypatch.setattr(QtDBus.QDBusConnection, "sessionBus", staticmethod(broken))
    system.pick_window(lambda info, error: got.append((info, error)))
    assert got[2] == (None, "RuntimeError: no QtDBus here") and not system._picking
