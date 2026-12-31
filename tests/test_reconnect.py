"""Looking for a mouse that isn't there, and finding it again."""

import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from g502hub import settings  # noqa: E402
from g502hub.device import DeviceAsleep, DeviceNotFound, NoPermission  # noqa: E402
from g502hub.gui import state as state_module  # noqa: E402
from g502hub.gui.state import POLL_MS, RECONNECT_MS, WIRELESS_POLL_MS, MouseState  # noqa: E402
from test_computer import HostG502  # noqa: E402


@pytest.fixture
def looks(monkeypatch, tmp_path):
    """Every time the app looked for the mouse. looks.missing: why there is none, or None."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")

    class Looks(list):
        missing, mouse = DeviceNotFound("no mouse"), HostG502()

        def open(self):
            self.append(time.monotonic())
            if self.missing is not None:
                raise self.missing
            return self.mouse
    found = Looks()
    monkeypatch.setattr(state_module, "G502", found.open)
    return found


@pytest.mark.parametrize("missing", [DeviceNotFound("no mouse"), DeviceAsleep("G502 HERO"), NoPermission("no rule")])
@pytest.mark.parametrize("index, pace", [(0xFF, POLL_MS), (1, WIRELESS_POLL_MS)])
def test_started_without_a_mouse(looks, missing, index, pace):
    """It's looked for once more soon after the start, then as often as one that was unplugged: every
    look scans the system's devices and shows its two messages."""
    looks.missing, looks.mouse.index = missing, index
    state = MouseState()
    timer = state._poll_timer

    def due():
        timer.timeout.emit()
        state.bridge.wait_idle()
        return len(looks), timer.interval()
    try:
        state.start()
        state.bridge.wait_idle()
        assert (len(looks), timer.interval()) == (1, POLL_MS) and timer.isActive()
        timer.stop()  # from here on by hand, however slow this machine is
        assert [due(), due(), due()] == [(2, RECONNECT_MS), (3, RECONNECT_MS), (4, RECONNECT_MS)]
        looks.missing = None
        assert due() == (5, pace) and state.connected
        looks.mouse.gone = True  # unplugged
        assert due() == (5, RECONNECT_MS) and not state.connected
        looks.mouse.gone = False
        assert due() == (6, pace) and state.connected
    finally:
        state.shutdown()


def test_the_first_read_may_take_longer_than_a_look(looks):
    """A mouse behind a receiver takes seconds to read: it's still asked at its usual pace afterwards."""
    looks.missing, looks.mouse.index = None, 1
    state = MouseState()
    try:
        state.load()
        state._poll()
        assert not state.connected and state._poll_timer.interval() == RECONNECT_MS
        state.bridge.wait_idle()
        assert state.connected and len(looks) == 1 and state._poll_timer.interval() == WIRELESS_POLL_MS
    finally:
        state.shutdown()
