"""The window in the tray, where it can be for days: its page isn't filled again until somebody can see it."""

import time
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QWidget  # noqa: E402

from g502hub import context, keylabels, settings  # noqa: E402
from g502hub.effects import macroplayer  # noqa: E402
from g502hub.gui import app as app_mod, mouse_view, rules_engine, state as state_module, system  # noqa: E402
from g502hub.gui.pages.games import GamesPage  # noqa: E402
from g502hub.rules import Rule  # noqa: E402
from test_computer import HostG502  # noqa: E402


def in_front(app, title=""):
    return context.Context(app=app, title=title, pid=None, game=None, media=())


class Watcher:
    """The desktop: what's in front is `now`."""
    errors, only_on_plasma, no_dbus_fast = {}, False, False

    def __init__(self):
        self.now = in_front("plasmashell")

    def current(self):
        return self.now

    def stop(self):
        pass


class Window(app_mod.MainWindow):
    """The app's window, whole, on a simulated mouse."""

    def __init__(self):
        super().__init__()
        self.settle()

    def settle(self, timeout=3.0):
        """Let the device thread finish and the event loop deliver and delete what waits."""
        deadline = time.monotonic() + timeout
        for _ in range(3):
            QApplication.processEvents()
            while self.state.bridge.pending:
                assert time.monotonic() < deadline, "it never settled"
                QApplication.processEvents()
                time.sleep(0.001)
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)

    def see(self, app, title=""):
        """Another window comes to the front, or this one changes its title; and the engine looks."""
        self.rules.watcher.now = in_front(app, title)
        self.rules._tick()
        self.settle()

    def dpi_button(self, index):
        """The mouse goes to another DPI level by itself, and the next poll finds it."""
        self.state.bridge._worker.dev.dpi_index = index
        self.state._poll()
        self.settle()
        assert self.state.dpi_index == index

    def shut(self):
        """What quit() stops, without the event loop, which the other tests need."""
        for stop in (self.rules.stop, self.lua.shutdown, self.macros.shutdown, self.live.shutdown, self.state.shutdown):
            stop()
        self.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@pytest.fixture
def make_window(monkeypatch, tmp_path):
    """make_window() -> the window, open, with its own mouse read. Nothing here reaches the desktop, the network,
    this computer's programs or the real settings, profiles and backups."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "PATH", tmp_path / "g502-hub" / "settings.json")
    settings.update(tour_done=True, tray_hint_shown=True, update_check=False)
    monkeypatch.setattr("g502hub.backup.save", lambda *a, **k: tmp_path / "backup.json")
    monkeypatch.setattr(state_module, "G502", HostG502)
    monkeypatch.setattr(macroplayer, "_UInputBackend", None)
    monkeypatch.setattr(mouse_view.MouseView, "fetch_photo", lambda self: None)
    monkeypatch.setattr(keylabels, "current_layout", lambda: ("us", ""))
    monkeypatch.setattr(system, "show_osd", lambda *a, **k: None)
    monkeypatch.setattr(system, "process_running", lambda name: False)
    monkeypatch.setattr(context, "installed_games", lambda: [])
    monkeypatch.setattr(app_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    monkeypatch.setattr(app_mod, "RELEASE_AFTER_MS", 0)
    monkeypatch.setattr(rules_engine.RulesEngine, "start", lambda self: setattr(self, "watcher", Watcher()))
    made = []

    def make():
        w = Window()
        made.append(w)
        assert w.state.connected and len(w.state.profiles) == 5
        w.show()
        w.settle()
        return w
    yield make
    for w in made:
        w.shut()


@pytest.fixture
def window(make_window):
    return make_window()


def to_tray(window):
    window.close()
    window.settle()
    assert window.isHidden() and window.state.connected
    assert window.view._photo is None and window.backdrop._cache is None  # given back (release)


def looks(widget):
    """What a page (or the window) shows, widget by widget: its words, its choices, what's chosen."""
    return [(type(w).__name__, w.isEnabled(), w.text() if hasattr(w, "text") else None,
             w.isChecked() if isinstance(w, QAbstractButton) else None,
             [w.itemText(i) for i in range(w.count())] + [w.currentText()] if isinstance(w, QComboBox) else None)
            for w in widget.findChildren(QWidget) if w.isVisibleTo(widget)]


def counting(monkeypatch, page, name):
    """Count the calls of one of a page's methods."""
    calls, real = [], getattr(page, name)
    monkeypatch.setattr(page, name, lambda *a: (calls.append(1), real(*a))[1])
    return calls


@pytest.mark.parametrize("kind", app_mod.RAIL, ids=lambda kind: kind.__name__)
def test_every_page_shows_after_the_tray_what_it_shows_when_left_open(make_window, monkeypatch, kind):
    stayed, hidden = make_window(), make_window()
    for w in (stayed, hidden):
        w.open_page(kind)
        w.settle()
    assert looks(hidden) == looks(stayed)
    to_tray(hidden)
    made = counting(monkeypatch, hidden.page, "reset"), counting(monkeypatch, hidden.page, "refresh")
    for w in (stayed, hidden):
        w.state.activate(2)
        w.settle()
        w.dpi_button(1)
        w.dpi_button(0)
        for slot in (5, 3):  # whose lights stand still, for the picture
            w.state.activate(slot)
            w.settle()
        assert w.state.active_slot == 3
    assert made == ([], [])  # nobody saw it
    hidden._show_window()
    hidden.settle()
    assert len(made[0]) == 1 and len(made[1]) <= 1  # reset() makes it again through refresh()
    for w in (stayed, hidden):
        w._clear_status()  # it fades out by itself, at a time of its own
    assert looks(hidden) == looks(stayed)
    assert "3" in hidden.profile_box.text() and hidden.live_dpi.dpi == hidden.state.profile().dpi[0]
    assert hidden.grab().toImage() == stayed.grab().toImage()  # all of it: the page, the mouse, the room light
    to_tray(hidden)
    hidden._show_window()
    hidden.settle()
    assert len(made[0]) == 1  # once is enough


def test_after_the_tray_the_page_shows_the_dpi_level_the_mouse_is_on(window, monkeypatch):
    assert isinstance(window.page, app_mod.SensitivityPage) and window.state.dpi_index != 2
    made = counting(monkeypatch, window.page, "refresh")
    to_tray(window)
    window.dpi_button(3)
    window.dpi_button(2)
    assert made == []
    window._show_window()
    assert len(made) == 1 and window.page.now.dpi == window.live_dpi.dpi == window.state.profile().dpi[2]


def test_after_the_tray_a_new_dpi_level_doesnt_change_the_script_thats_open(window):
    """Another profile shows its own script; another DPI level is no reason to leave the one being read."""
    window.open_page(app_mod.ScriptsPage)
    window.page.open_slot(4)
    to_tray(window)
    window.dpi_button(3)
    window._show_window()
    assert window.page._slot == 4
    to_tray(window)
    window.state.activate(2)
    window.settle()
    window.dpi_button(0)  # and after the switch another level: it's still another profile
    window._show_window()
    assert window.page._slot == 2


def test_a_window_opened_while_the_mouse_is_away_is_right_once_its_back(window):
    window.open_page(app_mod.SensitivityPage)
    to_tray(window)
    window.state.activate(2)
    window.settle()
    window.state.bridge._worker.dev.gone = True  # unplugged
    window.state._poll()
    window.settle()
    assert not window.state.connected
    window._show_window()
    window.settle()
    assert window.side.isHidden() and window.center.currentWidget() is window.placeholder
    window.state._poll()  # plugged in again: the app opens it anew
    window.settle()
    assert window.state.connected and not window.side.isHidden()
    before = looks(window)
    window.page.reset()
    window.settle()
    assert looks(window) == before  # nothing was left to bring up to date


def test_the_rules_page_is_made_again_once_for_all_that_happened(window, monkeypatch):
    window.rules.add(Rule("Browser", "app", "firefox", slot=3))
    window.open_page(GamesPage)
    to_tray(window)
    window.see("firefox", "News")  # the rule comes on, and with it its profile
    assert window.state.active_slot == 3 and window.rules.active is not None
    made = counting(monkeypatch, window.page, "_show_rules")
    window._show_window()
    window.settle()
    assert len(made) == 1 and [w.text() for w in window.page.rule_list.itemAt(0).widget().findChildren(QLabel)
                               ][:2] == ["Browser", "ACTIVE"]
