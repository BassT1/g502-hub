"""What the app gives back: a menu when it closes; in the tray the window's pictures and buffers, and what
the C library kept of them. And what it doesn't take before it's needed: numpy."""

import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
import shiboken6  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, QPointF, QSize, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QMainWindow, QMenu, QVBoxLayout, QWidget,  # noqa: E402
                               QWidgetAction)

from g502hub import scripts  # noqa: E402
from g502hub.gui import app as app_mod, chrome, photo, system  # noqa: E402
from g502hub.gui.mouse_view import MouseView  # noqa: E402
from g502hub.rules import Rule  # noqa: E402

GUI = Path(app_mod.__file__).parent


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def settle(app):
    """What the event loop does between two clicks: deliver what waits, delete what was asked to go."""
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    app.processEvents()


def living(kind=chrome.Menu):
    return [w for w in QApplication.allWidgets() if isinstance(w, kind)]


def open_menu():
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, chrome.Menu) and menu.isVisible()
    return menu


def rows(menu):
    return [a.defaultWidget() for a in menu.actions() if isinstance(a, QWidgetAction)
            and isinstance(a.defaultWidget(), chrome._Row)]


def in_event_loop(job):
    """Run job() from the event loop, as a click is, and return what it returned."""
    loop, out = QEventLoop(), []

    def run():
        try:
            out.append(job())
        finally:
            loop.quit()
    QTimer.singleShot(0, run)
    QTimer.singleShot(5000, loop.quit)  # never hang the suite
    loop.exec()
    return out[0]


# ------------------------------------------------------------ the menu itself

def test_a_menu_is_deleted_when_it_closes(app):
    parent = QWidget()
    settle(app)
    before = len(living())
    menu = chrome.Menu(parent)
    menu.row("Back up the mouse now", lambda: None, icon="shield")
    menu.popup(QPoint(10, 10))
    app.processEvents()
    assert menu.isVisible() and len(living()) == before + 1
    menu.close()
    assert shiboken6.isValid(menu)  # not in the middle of its own click
    settle(app)
    assert not shiboken6.isValid(menu) and len(living()) == before
    assert not parent.findChildren(QMenu)  # nor kept by the widget it was opened from


def click(row):
    """A real click's last half: the event Qt hands the row, from inside its own delivery."""
    QApplication.sendEvent(row, QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(5, 5), QPointF(5, 5),
                                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                            Qt.KeyboardModifier.NoModifier))


def test_a_clicked_row_can_open_a_dialog_before_its_menu_goes(app):
    """The row's action runs after the menu closed. A dialog in it spins the event loop: neither the
    menu nor the row that is still handling the click may be deleted under it."""
    parent = QWidget()
    seen = []

    def use_it():
        menu = chrome.Menu(parent)

        def ask():  # a question box, a file dialog: an event loop inside the action
            dialog = QEventLoop()
            QTimer.singleShot(30, dialog.quit)
            dialog.exec()
            seen.append((shiboken6.isValid(menu), shiboken6.isValid(row)))
        row = menu.row("Delete", ask, icon="trash", danger=True)
        menu.popup(QPoint(10, 10))
        click(row)
        seen.append((shiboken6.isValid(menu), shiboken6.isValid(menu) and menu.isVisible()))
        return menu
    menu = in_event_loop(use_it)
    assert seen == [(True, True), (True, False)]
    settle(app)
    assert not shiboken6.isValid(menu)


def test_a_menu_that_goes_with_its_parent_is_no_trouble(app):
    parent = QWidget()
    menu = chrome.Menu(parent)
    menu.popup(QPoint(10, 10))
    app.processEvents()
    parent.deleteLater()  # a card that is deleted with its menu open
    settle(app)
    assert not shiboken6.isValid(menu) and QApplication.activePopupWidget() is None


def test_a_menu_that_alone_still_holds_its_card_takes_it_along(app):
    """What a row does refers to the widget its menu belongs to, and can be all that still holds it. When
    the menu is deleted that widget goes too, and deletes its children: the menu, once more, unless it is
    kept until the menu is gone. That crashed, so it runs in a process of its own."""
    script = """
from PySide6.QtCore import QCoreApplication, QEvent, QPoint
from PySide6.QtWidgets import QApplication, QWidget
from g502hub.gui import chrome
app = QApplication([])
gone = []
def use_a_card():
    card = QWidget()
    card.destroyed.connect(lambda: gone.append("card"))
    menu = chrome.Menu(card)
    menu.destroyed.connect(lambda: gone.append("menu"))
    menu.row("Remove this level", lambda: card.hide(), icon="trash")
    menu.popup(QPoint(10, 10))
    menu.close()
use_a_card()  # nothing holds the card now but its menu's row
app.processEvents()
QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
print(*gone)
"""
    done = subprocess.run([sys.executable, "-c", script], cwd=GUI.parents[1], capture_output=True, text=True,
                          timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert (done.returncode, done.stdout.split()) == (0, ["menu", "card"]), done.stderr[-2000:]


# ------------------------------------------------------------ every place that opens one

class TopBar(app_mod.MainWindow):
    """The window's own menu code on a bare window: no mouse, no engines, no tray."""

    def __init__(self, state):
        QMainWindow.__init__(self)
        self.state, self.opened, self.tours = state, [], []
        self.profile_box, self.device_chip, self.help_btn = QWidget(self), QWidget(self), QWidget(self)

    def open_page(self, kind):
        self.opened.append(kind)

    def start_tour(self):
        self.tours.append(1)


@pytest.fixture
def window(app):
    profile = lambda name: SimpleNamespace(label=name, report_rate_hz=1000, leds=[])  # noqa: E731
    kept = SimpleNamespace(id="c0000001", profile=profile("Game"))
    activated = []
    state = SimpleNamespace(
        directory=SimpleNamespace(entries=[SimpleNamespace(enabled=True), SimpleNamespace(enabled=False)]),
        profiles=[profile("Desktop"), profile(None)], active_slot=1, host_buttons=True, zones=[],
        computer_profiles=lambda: [kept], computer_id=None, name_of=lambda key: "Game", activate=activated.append,
        activated=activated, connected=True, firmware=[(0, "U1  01.00.B0001")], info=SimpleNamespace(profile_format=3),
        model="G502 X PLUS", connection="receiver", battery=(80, False))
    w = TopBar(state)
    yield w
    w.deleteLater()


def test_the_top_bars_menus_leave_nothing_behind(app, window):
    settle(app)
    before = len(living())
    for _ in range(15):
        for open_it in (window._profile_menu, window._device_menu, window._help_menu):
            open_it()
            app.processEvents()
            assert len(living()) == before + 1
            open_menu().close()
            settle(app)
    assert len(living()) == before and not window.findChildren(QMenu)


def test_their_rows_still_do_what_they_say(app, window):
    window._profile_menu()
    second = next(r for r in rows(open_menu()) if r.title.startswith("2"))
    second.clicked.emit()
    assert window.state.activated == [2] and QApplication.activePopupWidget() is None
    settle(app)
    window._profile_menu()
    rows(open_menu())[-1].clicked.emit()  # Manage profiles
    assert window.opened == [app_mod.ProfilesPage]
    settle(app)
    window._help_menu()
    rows(open_menu())[0].clicked.emit()
    assert window.tours == [1]
    settle(app)
    assert not living()


def test_clicking_the_pill_again_opens_a_new_menu_not_the_old_one(app, window):
    window._profile_menu()
    first = open_menu()
    first.close()  # the click outside it that closes it also lands on the pill
    window._profile_menu()
    settle(app)
    second = open_menu()
    assert not shiboken6.isValid(first) and second.isVisible() and len(rows(second)) == 4
    second.close()
    settle(app)


def test_the_pages_menus_leave_nothing_behind(app, monkeypatch):
    from g502hub.gui.pages import computer_profiles, games, scripts as scripts_page, sensitivity
    level = sensitivity.LevelRow()
    level.show_level(3, 2, 3200, [(100, 25600, 50)], False, False, False, True)
    state = MagicMock(active_key=1, factory=[1], profiles=[MagicMock()] * 5, zones=[])
    state.name_of.side_effect = lambda key: f"Profile {key}"
    section = computer_profiles.ComputerProfiles(state)
    card = computer_profiles.ComputerCard(section, "c0000001")
    rule = Rule("Anime", "media", "one piece", lighting="breathing", color="#ff8a00")
    rule_card = games.RuleCard(MagicMock(), rule, False, {})
    monkeypatch.setattr(scripts_page.luaenv, "check_syntax", lambda src: None)
    engine = MagicMock(available=True, running=False, running_slot=None, error=None, loading=False, keyboard_error=None)
    engine.get.side_effect = lambda slot: scripts.ProfileScript()
    engine.log_tail.return_value = []
    slots = [SimpleNamespace(label="Desktop", name="Desktop")]
    lua_state = MagicMock(active_slot=1, profiles=slots)
    lua_state.profile.side_effect = lambda n: slots[n - 1]
    lua = scripts_page.ScriptsPage(lua_state, MagicMock(), MagicMock(), engine)
    anchor = QWidget()
    openers = (level._menu, card._menu, section._new_menu, lambda: rule_card._menu(anchor), lua._show_examples)
    settle(app)
    before = len(living())
    for _ in range(10):
        for open_it in openers:
            open_it()
            app.processEvents()
            menu = open_menu()
            assert len(living()) == before + 1 and rows(menu)
            menu.close()
            settle(app)
    assert len(living()) == before
    for owner in (level, card, section, rule_card, lua.example_btn):
        assert not owner.findChildren(QMenu)
    lua._show_examples()
    rows(open_menu())[0].clicked.emit()  # and a row from a page still does its job
    assert lua.editor.toPlainText().strip()
    settle(app)
    for w in (level, section, card, rule_card, lua.center, lua.panel, anchor):
        w.deleteLater()


# ------------------------------------------------------------ the menus that are meant to stay

def test_the_tray_menu_stays(app, monkeypatch):
    monkeypatch.setattr(app_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    shown = []

    class Main(QWidget):
        _tray_live_toggled = quit = _show_tray = lambda self, *_: None

        def _show_window(self):
            shown.append(1)
    window = Main()
    tray = app_mod.MainWindow._make_tray(window)
    tray.hide()
    menu = tray.contextMenu()
    for _ in range(5):
        menu.popup(QPoint(10, 10))
        app.processEvents()
        menu.close()
        settle(app)
    assert shiboken6.isValid(menu) and tray.contextMenu() is menu
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == ["Open G502 Hub", "Live lighting", "Quit"]
    menu.actions()[0].trigger()
    assert shown == [1]
    window.deleteLater()


def test_a_buttons_own_menu_stays(app):
    from g502hub.gui.pages import games, profiles
    card = profiles.SlotCard(MagicMock(), 2)
    engine = MagicMock(seen_media=["A song"], seen_apps=["firefox"], rules=[], error=None, context=None, active=None,
                       grace_s=1.0)  # the wait slider reads it
    engine.watcher.errors, engine.watcher.only_on_plasma, engine.watcher.no_dbus_fast = {}, False, False
    page = games.GamesPage(MagicMock(connected=True, zones=[1, 2], profiles=[MagicMock()] * 5), MagicMock(), MagicMock(), engine)
    for button in (card.more, page.add_btn):
        menu = button.menu()
        for _ in range(5):
            menu.popup(QPoint(10, 10))
            app.processEvents()
            assert menu.isVisible() and len(menu.actions()) >= 4  # the rules page fills its own each time
            menu.close()
            settle(app)
        assert shiboken6.isValid(menu) and button.menu() is menu
    assert card.copy_actions and all(shiboken6.isValid(a) for a in card.copy_actions.values())  # its submenu too
    for w in (card, page.panel):
        w.deleteLater()


def test_a_plain_menu_is_always_given_to_a_button_or_the_tray():
    """A QMenu that is built for one showing would be kept by its parent for good (chrome.Menu isn't).
    The ones there are stay for a reason: each is handed to setMenu or setContextMenu."""
    made = 0
    for path in sorted(GUI.rglob("*.py")):
        source = path.read_text()
        for name in re.findall(r"^\s*([\w.]+) = QMenu\(", source, re.M):
            made += 1
            assert re.search(rf"\.set(Context)?Menu\({re.escape(name)}\)", source), f"{path.name}: {name}"
        assert len(re.findall(r"\bQMenu\(", source)) == len(re.findall(r"^\s*[\w.]+ = QMenu\(", source, re.M)), path.name
    assert made >= 3


# ------------------------------------------------------------ the window, closed to the tray

class Shell(app_mod.MainWindow):
    """The window's own part in closing to the tray and showing again: no mouse, pages or engines."""

    def __init__(self, tray=True):
        QMainWindow.__init__(self)
        self.log = []
        self.backdrop = chrome.Backdrop()
        self.view = MouseView()
        self.backdrop.stage = self.view
        QVBoxLayout(self.backdrop).addWidget(self.view)
        self.setCentralWidget(self.backdrop)
        self.resize(900, 620)
        self.pages, self.side = [None], SimpleNamespace(currentIndex=lambda: 0)
        self.state = SimpleNamespace(sync_leds=lambda older_than: self.log.append("leds"))
        self.tray = SimpleNamespace(showMessage=lambda *a: self.log.append("hint")) if tray else None

    def resizeEvent(self, e):  # the rail's part isn't here
        QMainWindow.resizeEvent(self, e)

    def show_page(self, i):
        self.pages[i] = object()
        self.log.append("page")

    def start_tour(self):
        self.log.append("tour")

    def quit(self):
        self.log.append("quit")

    def kept(self):
        """What it holds for showing: the room light, the photo, its floor, and a store of its own size."""
        store = self.backingStore()
        return (self.backdrop._cache is not None, self.view._photo is not None, self.view._backdrop is not None,
                store is not None and store.size() == self.size())


@pytest.fixture
def prefs(monkeypatch):
    """The app's settings, not the ones of whoever runs the tests."""
    saved = {"close_to_tray": True, "tray_hint_shown": True}
    monkeypatch.setattr(app_mod.settings, "load", lambda: dict(saved))
    monkeypatch.setattr(app_mod.settings, "update", lambda **kw: saved.update(kw))
    monkeypatch.setattr(app_mod, "RELEASE_AFTER_MS", 0)
    return saved


def on_screen(window):
    """The pixels in the window's store: what the desktop is given to show."""
    return window.screen().grabWindow(window.winId()).toImage()


def shown(app, window, how=None):
    (how or window.show)()
    settle(app)
    assert window.isVisible() and window.kept() == (True, True, True, True)
    picture = on_screen(window)
    assert picture.size() == window.size() and picture == window.grab().toImage()  # all of it painted
    return picture


def to_tray(app, window):
    window.close()
    assert window.isHidden()
    settle(app)  # the moment later
    settle(app)


def test_the_pictures_are_given_back_and_drawn_again(app):
    backdrop, view = chrome.Backdrop(), MouseView()
    for widget, held in ((backdrop, ("_cache", "_key")), (view, ("_photo", "_photo_key", "_backdrop", "_backdrop_key"))):
        widget.resize(640, 480)
        before = widget.grab().toImage()
        assert all(getattr(widget, name) is not None for name in held)
        widget.release()
        assert all(getattr(widget, name) is None for name in held)
        widget.release()  # with nothing to give
        assert widget.grab().toImage() == before and getattr(widget, held[0]) is not None
        widget.deleteLater()


def test_closed_to_the_tray_the_window_gives_its_pictures_and_buffers_back(app, prefs, monkeypatch):
    monkeypatch.setattr(app_mod, "RELEASE_AFTER_MS", 60_000)
    window = Shell()
    shown(app, window)
    window.close()
    settle(app)
    assert window.isHidden() and window.kept() == (True, True, True, True)  # not in the middle of closing
    assert window.log == ["page", "leds"]  # it stays in the tray: nothing quits
    handed_back = []
    monkeypatch.setattr(system, "give_back_memory", lambda: handed_back.append(window.kept()))
    window.release()  # the moment later
    assert window.kept() == (False, False, False, False) and window.backingStore().size() == QSize(1, 1)
    assert handed_back == [(False, False, False, False)]  # and then the C library gives back what it kept of them
    window.show()
    window.release()
    assert len(handed_back) == 1  # an open window is left alone altogether
    window.deleteLater()


def test_the_small_store_is_painted_once_so_the_desktop_lets_the_buffers_go(app, prefs, monkeypatch):
    """Making the store one pixel large frees nothing on Wayland by itself: the buffers go when the store is
    next painted, and a hidden window isn't painted. Without the empty paint all of them stay in the tray,
    and nothing else here would notice."""
    monkeypatch.setattr(app_mod, "RELEASE_AFTER_MS", 60_000)
    window = Shell()
    shown(app, window)
    window.close()
    settle(app)
    store, calls = window.backingStore(), []

    def noting(name, call):
        return lambda *args: (calls.append((name, *args[:1])), call(*args))[1]

    watched = SimpleNamespace(size=store.size, resize=noting("resize", store.resize),
                              beginPaint=noting("begin", store.beginPaint), endPaint=noting("end", store.endPaint))
    window.backingStore = lambda: watched
    window.release()
    assert [call[0] for call in calls] == ["resize", "begin", "end"] and calls[0][1] == QSize(1, 1)
    del window.backingStore
    window.deleteLater()


@pytest.mark.parametrize("maximised", [False, True])
def test_the_window_comes_back_from_the_tray_as_it_was(app, prefs, maximised):
    window = Shell()
    before = shown(app, window, window.showMaximized if maximised else None)
    size, place = window.size(), window.normalGeometry()
    for _ in range(3):  # the tray icon, its menu and a second start all end in _show_window
        to_tray(app, window)
        assert window.kept() == (False, False, False, False)
        assert (window.size(), window.isMaximized(), window.normalGeometry()) == (size, maximised, place)
        assert shown(app, window, window._show_window) == before  # painted whole, and the same picture
        assert (window.size(), window.isMaximized(), window.normalGeometry()) == (size, maximised, place)
    assert window.log == ["page"] + ["leds"] * 4  # each showing still catches up with the mouse's lights
    window.deleteLater()


def test_the_tour_waiting_for_the_window_still_starts(app, prefs):
    window = Shell()
    shown(app, window)
    to_tray(app, window)
    window._tour_pending = True
    shown(app, window, window._show_window)
    assert window._tour_pending is False and window.log == ["page", "leds", "leds"]
    window.deleteLater()  # the tour's own start, 400 ms on, goes with it


def test_opened_again_before_the_moment_is_up_it_keeps_everything(app, prefs):
    window = Shell()
    before = shown(app, window)
    window.close()
    shown(app, window, window._show_window)
    window.release()  # the moment is up, with the window open again
    assert window.kept() == (True, True, True, True) and on_screen(window) == before
    window.deleteLater()


def test_a_window_never_shown_or_closed_twice_is_no_trouble(app, prefs):
    window = Shell()
    window.release()  # started in the tray: there's no store yet
    assert window.backingStore() is None and window.kept() == (False, False, False, False)
    window.close()  # closed without ever being shown
    settle(app)
    settle(app)
    assert window.log == []
    before = shown(app, window)
    assert window.log == ["page", "leds"]  # its first showing builds the page, as ever
    to_tray(app, window)
    store = window.backingStore()
    calls = []
    watched = SimpleNamespace(size=store.size, resize=lambda *a: calls.append("resize"),
                              beginPaint=lambda *a: calls.append("begin"), endPaint=lambda: calls.append("end"))
    window.backingStore = lambda: watched
    window.close()  # closed again while it is in the tray
    settle(app)
    settle(app)
    window.release()
    assert calls == []  # the store is one pixel already
    del window.backingStore
    assert shown(app, window, window._show_window) == before
    window.deleteLater()


def test_a_hidden_window_that_lost_its_platform_window_keeps_its_store(app, prefs, monkeypatch):
    """Qt destroys a hidden window's platform window when the screens change. Its store is still there, but
    painting on it without the window crashes on Wayland: the pictures go, the buffers wait for the next show."""
    monkeypatch.setattr(app_mod, "RELEASE_AFTER_MS", 60_000)
    window = Shell()
    before = shown(app, window)
    window.close()
    window.windowHandle().destroy()
    settle(app)
    store, calls = window.backingStore(), []
    watched = SimpleNamespace(size=store.size, resize=lambda *a: calls.append("resize"),
                              beginPaint=lambda *a: calls.append("begin"), endPaint=lambda: calls.append("end"))
    window.backingStore = lambda: watched
    window.release()
    assert calls == [] and (window.backdrop._cache, window.view._photo, window.view._backdrop) == (None, None, None)
    del window.backingStore
    assert shown(app, window, window._show_window) == before
    window.close()  # and with its window back, the next time in the tray gives the buffers back too
    window.release()
    assert window.kept() == (False, False, False, False)
    window.deleteLater()


def test_closing_quits_where_the_app_doesnt_stay_in_the_tray(app, prefs):
    prefs["close_to_tray"] = False
    window, no_tray = Shell(), Shell(tray=False)
    for w in (window, no_tray):
        shown(app, w)
        released = []
        w.release = lambda released=released: released.append(1)
        w.close()
        settle(app)
        settle(app)
        assert w.log == ["page", "leds", "quit"] and released == []
        w.deleteLater()
    prefs["close_to_tray"] = True  # asked to stay, but there's no tray to stay in
    last = Shell(tray=False)
    shown(app, last)
    last.close()
    assert last.log == ["page", "leds", "quit"]
    last.deleteLater()


def test_minimised_the_window_keeps_everything(app, prefs):
    window = Shell()
    shown(app, window)
    window.showMinimized()
    settle(app)
    settle(app)
    assert window.isMinimized() and window.kept() == (True, True, True, True)
    window.deleteLater()


def test_a_menu_or_a_dialog_left_open_is_left_alone(app, prefs):
    window = Shell()
    before = shown(app, window)
    reference = QDialog(window)  # the Lua reference: a window of its own that may stay open
    reference.show()
    menu = chrome.Menu(window.backdrop)
    menu.row("Back up the mouse now", lambda: None)
    menu.popup(QPoint(10, 10))
    settle(app)
    to_tray(app, window)
    assert window.kept() == (False, False, False, False)
    assert reference.isVisible() and shiboken6.isValid(menu) and menu.isVisible()
    menu.close()
    settle(app)
    assert not shiboken6.isValid(menu)
    assert shown(app, window, window._show_window) == before and reference.isVisible()
    window.deleteLater()


# ------------------------------------------------------------ what the C library kept

class Libc:
    """glibc as far as the app uses it."""

    def __init__(self, calls):
        self.malloc_trim = lambda pad: calls.append(("malloc_trim", pad)) or 1


def test_freed_memory_is_handed_back_to_the_system(monkeypatch):
    calls = []
    monkeypatch.setattr(system.gc, "collect", lambda: calls.append("gc") or 0)
    monkeypatch.setattr(system.ctypes, "CDLL", lambda name: calls.append(("CDLL", name)) or Libc(calls))
    assert system.give_back_memory() is None
    # Python's own garbage first, then the C library the app already runs on (no name: none is loaded for it)
    assert calls == ["gc", ("CDLL", None), ("malloc_trim", 0)]


def test_with_another_c_library_nothing_happens_and_nothing_fails(monkeypatch):
    def no_such_library(name):
        raise OSError("no C library by that name")

    def broken(pad):
        raise ValueError("not this one")
    for cdll in (lambda name: SimpleNamespace(),  # musl, BSD: no malloc_trim
                 no_such_library,
                 lambda name: SimpleNamespace(malloc_trim=broken),
                 lambda name: SimpleNamespace(malloc_trim=None)):
        monkeypatch.setattr(system.ctypes, "CDLL", cdll)
        assert system.give_back_memory() is None


def test_on_this_system_it_runs_as_it_is():
    assert system.give_back_memory() is None  # the real call, whatever C library the tests run on


# ------------------------------------------------------------ numpy, only once it's needed

def test_the_app_starts_without_numpy():
    """It takes some 40 ms and 10 MB and starts a dozen threads: for the picture maths of live effects, the
    color wheel and a photo with lights in it, not for an app waiting in the tray."""
    script = "import sys, g502hub.gui.app, g502hub.cli; print(sorted(m for m in sys.modules if m == 'numpy'))"
    done = subprocess.run([sys.executable, "-c", script], cwd=GUI.parents[1], capture_output=True, text=True,
                          timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert (done.returncode, done.stdout.strip()) == (0, "[]"), done.stderr[-2000:]


def test_a_photo_without_lights_is_shown_as_it_is_without_numpy(app, monkeypatch):
    w, h = photo.X_PHOTO.size
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(QColor(40, 90, 200, 255))
    image.setPixelColor(7, 9, QColor(250, 10, 10, 128))
    monkeypatch.setitem(sys.modules, "numpy", None)  # importing it now would fail
    skin = photo.PhotoSkin(image, photo.X_PHOTO)
    assert skin.ready and skin.masks == {} and skin.base == image and skin.base is not image
