"""KWin can crash and come back, or start after the app: rules follow the window in front again."""

import asyncio
import threading
import time

import pytest

dbus_fast = pytest.importorskip("dbus_fast")
import dbus_fast.aio  # noqa: E402

from g502hub import context  # noqa: E402
from g502hub.context import KWIN_PLUGIN  # noqa: E402
from g502hub.rules import Rule, first_match  # noqa: E402

KWIN, BUS = "org.kde.KWin", "org.freedesktop.DBus"


class FakeKWin:
    """One run of KWin: which script it has, and what it answers. A new run starts with none."""

    def __init__(self, front, name=":1.7", not_ready=0, refuses=False):
        self.front, self.name, self.not_ready, self.refuses = front, name, not_ready, refuses
        self.loaded = self.running = False
        self.asked = []


class FakeBus:
    """A session bus with a KWin that goes and comes back. It hands out only the signals that were asked for."""

    unique_name = ":1.42"

    def __init__(self, kwin=None):
        self.kwin, self.handlers, self.rules, self.asleep = kwin, [], [], None
        self.connected = threading.Event()

    # ---- what the watcher uses

    async def connect(self):
        self.loop = asyncio.get_running_loop()
        return self

    def disconnect(self):
        pass

    def export(self, path, interface):
        assert path == "/Context"
        self.context = interface

    def add_message_handler(self, handler):
        self.handlers.append(handler)

    async def call(self, msg):
        await asyncio.sleep(0)  # the answer comes later, as on a real bus
        if msg.destination == BUS:
            if msg.member == "AddMatch":
                self.rules += msg.body
            return self._answer(*([["org.kde.KWin"]] if msg.member == "ListNames" else []))
        assert (msg.destination, msg.path, msg.interface) == (KWIN, "/Scripting", "org.kde.kwin.Scripting")
        kwin = self.kwin
        if kwin is None:
            return self._error("ServiceUnknown", "The name org.kde.KWin was not provided by any .service files")
        kwin.asked.append(msg.member)
        if kwin.not_ready:
            kwin.not_ready -= 1
            return self._error("UnknownObject", "No such object path '/Scripting'")
        if msg.member == "isScriptLoaded":
            return self._answer(kwin.loaded)
        if msg.member == "unloadScript":
            was, kwin.loaded, kwin.running = kwin.loaded, False, False
            return self._answer(was)
        if msg.member == "loadScript":
            assert msg.body[1] == KWIN_PLUGIN and self.unique_name in open(msg.body[0]).read()
            if kwin.loaded or kwin.refuses:
                return self._answer(-1)
            kwin.loaded = True
            return self._answer(0)
        assert msg.member == "start"
        kwin.running = kwin.loaded
        self._report()
        return self._answer()

    @staticmethod
    def _answer(*body):
        return dbus_fast.Message(message_type=dbus_fast.MessageType.METHOD_RETURN, reply_serial=1, body=list(body),
                                 signature="".join({bool: "b", int: "i", list: "as"}[type(b)] for b in body))

    @staticmethod
    def _error(name, text):
        return dbus_fast.Message(message_type=dbus_fast.MessageType.ERROR, reply_serial=1,
                                 error_name=f"org.freedesktop.DBus.Error.{name}", signature="s", body=[text])

    def _report(self):
        if self.kwin and self.kwin.running:
            self.context.ActiveWindow(*self.kwin.front)

    # ---- what happens on the desktop, from the test's thread

    def _soon(self, fn, *args):
        done = threading.Event()
        self.loop.call_soon_threadsafe(lambda: (fn(*args), done.set()))
        assert done.wait(3)

    def front(self, *window):
        self.kwin.front = window
        self._soon(self._report)

    def owner(self, name, old, new):
        """`name` goes from one program to another ("" is none)."""
        def tell():
            player = name.startswith(context.MPRIS_PREFIX)
            wanted = "arg0namespace='org.mpris.MediaPlayer2'" if player else f"arg0='{name}'"
            if any("NameOwnerChanged" in rule and wanted in rule for rule in self.rules):
                msg = dbus_fast.Message(message_type=dbus_fast.MessageType.SIGNAL, sender=BUS,
                                        path="/org/freedesktop/DBus", interface=BUS, member="NameOwnerChanged",
                                        signature="sss", body=[name, old, new])
                for handler in self.handlers:
                    handler(msg)
        self._soon(tell)

    def kwin_goes(self):
        gone, self.kwin = self.kwin, None
        self.owner(KWIN, gone.name, "")

    def kwin_comes(self, kwin):
        self.kwin = kwin
        self.owner(KWIN, "", kwin.name)


def wait_for(what, seconds=3.0):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.002)


@pytest.fixture
def started(tmp_path, monkeypatch):
    """Starts a watcher on a fake bus, once it has asked for everything."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(context, "KWIN_TRIES_S", (0, 0.03, 0.06))
    watchers = []

    def start(kwin):
        bus = FakeBus(kwin)
        monkeypatch.setattr(dbus_fast.aio, "MessageBus", lambda: bus)
        w = context.ContextWatcher(proc=tmp_path / "proc", steam=tmp_path)
        watchers.append(w)
        w.start()
        wait_for(lambda: w.current().app or w.errors)
        return w, bus

    yield start
    for w in watchers:
        w.stop()


def app(w):
    return w.current().app


def test_after_kwin_restarts_the_window_in_front_is_seen_again(started):
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    assert app(w) == "konsole"
    for n, name in enumerate(("Firefox", "Gimp", "Kate")):
        bus.kwin_goes()
        assert w.current() == context.Context("", "", None, None, ())  # nothing we know of is in front
        bus.kwin_comes(kwin := FakeKWin((name, "a title", str(n + 20)), name=f":1.{n + 20}"))
        wait_for(lambda: app(w) == name.lower())
        assert kwin.asked == ["isScriptLoaded", "loadScript", "start"]
        bus.front("Dolphin", "Home", "11")
        assert (w.current().app, w.current().title, w.current().pid) == ("dolphin", "Home", 11)
    assert w.errors == {}


def test_a_rule_for_an_app_ends_while_kwin_is_gone(started):
    w, bus = started(FakeKWin(("Gimp", "photo", "10")))
    rule = Rule("Gimp", "app", "gimp")
    assert first_match([rule], w.current()) is rule
    bus.kwin_goes()
    assert first_match([rule], w.current()) is None
    bus.kwin_comes(FakeKWin(("Gimp", "photo", "10")))
    wait_for(lambda: first_match([rule], w.current()) is rule)


def test_kwin_replaced_in_one_go_gets_the_script_too(started):
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    bus.kwin = FakeKWin(("Firefox", "", "20"), name=":1.8")
    bus.owner(KWIN, ":1.7", ":1.8")
    wait_for(lambda: app(w) == "firefox")


def test_kwin_that_isnt_ready_for_scripts_yet_is_asked_again(started):
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    bus.kwin_goes()
    bus.kwin_comes(FakeKWin(("Firefox", "", "20"), not_ready=2))
    wait_for(lambda: app(w) == "firefox")
    assert w.errors == {}


def test_kwin_that_wont_take_the_script_is_an_error_until_the_next_one(started):
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    bus.kwin_goes()
    bus.kwin_comes(kwin := FakeKWin(("Firefox", "", "20"), refuses=True))
    wait_for(lambda: kwin.asked.count("loadScript") == 3)
    time.sleep(0.15)
    assert kwin.asked.count("loadScript") == 3  # not for ever
    assert "refused" in w.errors["kwin"] and app(w) == "" and not w.only_on_plasma
    bus.kwin_goes()
    bus.kwin_comes(FakeKWin(("Gimp", "", "21")))
    wait_for(lambda: app(w) == "gimp")
    assert w.errors == {}


def test_kwin_that_starts_after_the_app_is_followed(started):
    w, bus = started(None)
    assert w.only_on_plasma and app(w) == ""
    wait_for(lambda: any(KWIN in rule for rule in bus.rules))
    bus.kwin_comes(FakeKWin(("Firefox", "", "20")))
    wait_for(lambda: app(w) == "firefox")
    assert w.errors == {} and not w.only_on_plasma


def test_a_player_that_comes_and_goes_doesnt_clear_the_window(started):
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    bus.owner("org.mpris.MediaPlayer2.vlc", "", ":1.30")
    bus.owner("org.mpris.MediaPlayer2.vlc", ":1.30", "")
    bus.owner("org.kde.KWinSomething", ":1.31", "")
    assert app(w) == "konsole"


def test_kwin_restarted_while_the_script_is_being_loaded_has_it_once(started, monkeypatch):
    first, second = FakeKWin(("Konsole", "~", "10")), FakeKWin(("Firefox", "", "20"), name=":1.8")
    answer, swapped = FakeBus.call, []

    async def call(bus, msg):
        reply = await answer(bus, msg)
        if msg.member == "isScriptLoaded" and not swapped:
            swapped.append(True)
            bus.kwin = second
            for new in ("", second.name):
                for handler in bus.handlers:
                    handler(dbus_fast.Message(message_type=dbus_fast.MessageType.SIGNAL, sender=BUS, path="/a",
                                              interface=BUS, member="NameOwnerChanged", signature="sss",
                                              body=[KWIN, "", new]))
        return reply

    monkeypatch.setattr(FakeBus, "call", call)
    w, bus = started(first)
    wait_for(lambda: app(w) == "firefox")
    time.sleep(0.15)
    assert second.running and w.errors == {}
    assert second.asked.count("loadScript") - second.asked.count("unloadScript") == 1


def test_kwin_that_goes_again_before_it_was_ready_isnt_asked_any_more(started):
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    bus.kwin_goes()
    bus.kwin_comes(FakeKWin(("Firefox", "", "20"), not_ready=99))
    wait_for(lambda: "kwin" in w.errors)
    bus.kwin_goes()
    time.sleep(0.15)
    assert not w.only_on_plasma  # this is Plasma, only without its KWin just now
    bus.kwin_comes(kwin := FakeKWin(("Gimp", "", "21")))
    wait_for(lambda: app(w) == "gimp")
    time.sleep(0.15)
    assert kwin.asked == ["isScriptLoaded", "loadScript", "start"] and w.errors == {}


def test_on_another_desktop_kwin_is_asked_for_once(started, monkeypatch):
    asked, answer = [], FakeBus.call

    async def call(bus, msg):
        if msg.destination == KWIN:
            asked.append(msg.member)
        return await answer(bus, msg)

    monkeypatch.setattr(FakeBus, "call", call)
    w, bus = started(None)
    time.sleep(0.15)
    assert asked == ["isScriptLoaded"] and w.only_on_plasma


def test_quitting_while_kwin_is_asked_again_leaves_nothing_behind(started, tmp_path, monkeypatch):
    monkeypatch.setattr(context, "KWIN_TRIES_S", (0, 30))
    w, bus = started(FakeKWin(("Konsole", "~", "10")))
    assert list(tmp_path.glob("g502hub-activewindow-*.js"))
    bus.kwin_goes()
    bus.kwin_comes(kwin := FakeKWin(("Firefox", "", "20"), not_ready=1))
    wait_for(lambda: "kwin" in w.errors)  # and now it waits
    t = time.monotonic()
    w.stop()
    assert time.monotonic() - t < 1 and w._loop is None and w._kwin_load.done()
    assert kwin.asked[-1] == "unloadScript" and not list(tmp_path.glob("g502hub-activewindow-*.js"))
