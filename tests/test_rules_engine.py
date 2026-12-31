"""Rules don't flicker: a moment without a match keeps the rule on, the lights and the profile with it."""

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from g502hub import context, settings  # noqa: E402
from g502hub.gui import rules_engine  # noqa: E402
from g502hub.gui.rules_engine import RulesEngine  # noqa: E402
from g502hub.rules import Rule  # noqa: E402


def playing(title):
    return context.Context(app="spotify", title=title, pid=None, game=None, media=(context.Media(
        player="spotify", identity="Spotify", title=title, artist="", album="", url="", status="Playing"),))


IDLE = context.Context(app="plasmashell", title="", pid=None, game=None, media=())
KATE = context.Context(app="kate", title="", pid=None, game=None, media=())


@pytest.fixture(autouse=True)
def own_settings(monkeypatch, tmp_path):
    """The engine saves its rules and its wait: never in the real settings file."""
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def engine(monkeypatch):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(rules_engine.time, "monotonic", lambda: clock.now)
    state = MagicMock(connected=True, heading_key=1)
    live = SimpleNamespace(override=None)
    live.set_override = lambda spec: setattr(live, "override", spec)
    e = RulesEngine(state, live)
    e.rules = [Rule("Spotify", "media", "spotify", lighting="audio", slot=2)]
    e.watcher = SimpleNamespace(current=lambda: e._ctx)
    e.clock = clock
    return e


def tick(e, ctx, seconds=0.3):
    e._ctx = ctx
    e.clock.now += seconds
    e._tick()


def test_a_short_gap_keeps_the_rule_on(engine):
    tick(engine, playing("Song A"))
    assert engine.active.name == "Spotify" and engine.live.override["lighting"] == "audio"
    engine.state.activate.assert_called_once_with(2, remember=False)
    for _ in range(5):  # 1.5 s between tracks: nothing playing
        tick(engine, IDLE)
    assert engine.active.name == "Spotify" and engine.live.override["lighting"] == "audio"
    tick(engine, playing("Song B"))
    assert engine.state.activate.call_count == 1  # never switched back and forth


def test_the_state_may_be_a_plain_stand_in():
    """The engine hands the state a function, as the macro engine does, and connects to no signal of it."""
    state = SimpleNamespace(connected=True, heading_key=1)
    e = RulesEngine(state, SimpleNamespace(override=None, set_override=lambda spec: None))
    assert state.resumed == e._show_over


def test_the_rule_ends_once_the_gap_lasts(engine):
    tick(engine, playing("Song A"))
    engine.state.heading_key = 2
    for _ in range(12):  # 3.6 s
        tick(engine, IDLE)
    assert engine.active is None and engine.live.override is None
    engine.state.activate.assert_called_with(1, remember=False)  # back to the profile from before


def test_a_game_or_window_rule_ends_sooner(engine):
    engine.rules = [Rule("Edit", "app", "kate", slot=3)]
    tick(engine, context.Context(app="kate", title="", pid=None, game=None, media=()))
    engine.state.heading_key = 3
    for _ in range(3):  # a notification has the focus for 0.6 s
        tick(engine, IDLE)
    assert engine.active.name == "Edit"
    for _ in range(3):  # 1.2 s: it's over
        tick(engine, IDLE)
    assert engine.active is None
    engine.state.activate.assert_called_with(1, remember=False)


def test_with_no_wait_a_game_or_window_rule_ends_at_once(engine):
    engine.rules = [Rule("Edit", "app", "kate", slot=3), Rule("Spotify", "media", "spotify", slot=2)]
    engine.set_grace(0)
    assert settings.load() == {"rule_grace_s": 0.0}
    tick(engine, KATE)
    engine.state.heading_key = 3
    tick(engine, IDLE)  # the next window never gets this profile's buttons (a second Alt+F4, say)
    assert engine.active is None
    engine.state.activate.assert_called_with(1, remember=False)
    tick(engine, playing("Song A"))  # a song still gets its 3 seconds
    for _ in range(5):
        tick(engine, IDLE)
    assert engine.active.name == "Spotify"


def test_the_wait_is_the_one_that_was_set(engine):
    engine.rules = [Rule("Edit", "app", "kate", slot=3)]
    engine.set_grace(2.5, save=False)
    assert not settings.PATH.exists()  # while the slider is dragged, nothing is written
    tick(engine, KATE)
    for _ in range(9):  # gone for 2.4 s
        tick(engine, IDLE)
    assert engine.active.name == "Edit"
    tick(engine, IDLE)  # 2.7 s
    assert engine.active is None
    tick(engine, KATE)
    for _ in range(4):  # 0.9 s
        tick(engine, IDLE)
    assert engine.active.name == "Edit"
    engine.set_grace(0.5, save=False)  # moved while it waits: the new wait counts from the next look
    tick(engine, IDLE)
    assert engine.active is None


@pytest.mark.parametrize("saved, wait", [
    ({}, 1.0), ({"rule_grace_s": 0}, 0.0), ({"rule_grace_s": 0.4}, 0.4), ({"rule_grace_s": 2}, 2.0),
    ({"rule_grace_s": 60}, 3.0), ({"rule_grace_s": 10 ** 400}, 3.0), ({"rule_grace_s": float("inf")}, 3.0),
    ({"rule_grace_s": -1}, 0.0), ({"rule_grace_s": float("-inf")}, 0.0), ({"rule_grace_s": float("nan")}, 1.0),
    ({"rule_grace_s": "soon"}, 1.0), ({"rule_grace_s": "0.5"}, 1.0), ({"rule_grace_s": True}, 1.0),
    ({"rule_grace_s": False}, 1.0), ({"rule_grace_s": None}, 1.0), ({"rule_grace_s": [0.5]}, 1.0)])
def test_the_wait_comes_from_the_settings_once(monkeypatch, saved, wait):
    loads = []
    monkeypatch.setattr(rules_engine.settings, "load", lambda: loads.append(1) or saved)
    e = RulesEngine(MagicMock(connected=True, heading_key=1),
                    SimpleNamespace(override=None, set_override=lambda spec: None))
    assert e.grace_s == wait and type(e.grace_s) is float
    assert (rules_engine.GRACE_S, rules_engine.GRACE_MAX_S, rules_engine.MEDIA_GRACE_S) == (1.0, 3.0, 3.0)
    e.rules = [Rule("Edit", "app", "kate", slot=3)]
    now = SimpleNamespace(ctx=KATE)
    e.watcher = SimpleNamespace(current=lambda: now.ctx)
    e._tick()
    now.ctx = IDLE
    for _ in range(5):
        e._tick()
    assert len(loads) == 1  # not read again at every look


def test_the_wait_is_kept_for_the_next_start(engine):
    engine.set_grace(0.4)
    engine.add(Rule("Edit", "app", "kate", slot=3))  # saving the rules keeps the wait, and the other way round
    engine.set_grace(0.7)
    again = RulesEngine(engine.state, engine.live)
    assert again.grace_s == 0.7 and [r.name for r in again.rules] == ["Spotify", "Edit"]
    engine.set_grace(7)  # further than the slider goes
    assert engine.grace_s == 3.0 and settings.load()["rule_grace_s"] == 3.0
    engine.set_grace("soon")
    assert engine.grace_s == 1.0 and settings.load()["rule_grace_s"] == 1.0


def test_one_more_look_is_set_for_the_end_of_the_wait(engine, app, monkeypatch):
    """Between two looks, 300 ms apart, a timer of its own ends a game, app or window rule on time."""
    timer, set_for = engine._grace_timer, []
    assert timer.isSingleShot() and timer.timerType() == Qt.TimerType.PreciseTimer
    start = timer.start
    monkeypatch.setattr(timer, "start", lambda ms: (set_for.append(ms), start(ms)))
    engine.rules = [Rule("Edit", "app", "kate", slot=3), Rule("Spotify", "media", "spotify", slot=2)]
    engine.watcher.stop = lambda: None
    engine.set_grace(0.5, save=False)
    tick(engine, KATE)
    tick(engine, IDLE)  # looked at by hand, as the other tests do: the wait is on, the timer isn't
    assert engine.active.name == "Edit" and not timer.isActive() and set_for == []
    engine._timer.start()  # as start() does. No event loop runs here, so no look comes by itself
    try:
        tick(engine, KATE)
        assert not timer.isActive()  # it matches: nothing to wait for
        tick(engine, IDLE)
        assert timer.isActive() and set_for == [510]  # it just stopped matching: over in 0.5 s
        tick(engine, IDLE, 0.2)
        assert engine.active.name == "Edit" and set_for == [510]  # the same wait: not set again
        tick(engine, KATE)
        assert not timer.isActive()  # back in front before it was over
        tick(engine, IDLE)
        assert timer.isActive() and set_for == [510, 510]
        engine.clock.now += 0.51
        timer.timeout.emit()  # the timer's own look ends the rule
        assert engine.active is None and not timer.isActive()

        tick(engine, playing("Song A"))
        tick(engine, IDLE)  # a media rule waits its 3 seconds from look to look
        assert engine.active.name == "Spotify" and not timer.isActive() and set_for == [510, 510]

        engine.set_grace(0, save=False)
        tick(engine, KATE)
        tick(engine, IDLE)  # no wait: this look ends it already
        assert engine.active is None and not timer.isActive() and set_for == [510, 510]

        engine.set_grace(0.5, save=False)
        tick(engine, KATE)
        engine.rules[0].enabled = False
        tick(engine, IDLE)  # turned off: over at once, whatever the wait
        assert engine.active is None and not timer.isActive() and set_for == [510, 510]

        engine.rules[0].enabled = True
        tick(engine, KATE)
        tick(engine, IDLE)
        assert timer.isActive() and set_for == [510, 510, 510]
    finally:
        engine.stop()
    assert not timer.isActive() and not engine._timer.isActive()


def test_a_short_wait_isnt_rounded_up_to_the_next_look(app):
    """With real timers and the real clock: the rule ends when its wait is over, without another look."""
    e = RulesEngine(MagicMock(connected=True, heading_key=1),
                    SimpleNamespace(override=None, set_override=lambda spec: None))
    e.rules = [Rule("Edit", "app", "kate", slot=3)]
    now = SimpleNamespace(ctx=KATE)
    e.watcher = SimpleNamespace(current=lambda: now.ctx, stop=lambda: None)
    e.set_grace(0.1, save=False)
    e._timer.setInterval(60_000)  # the regular looks stay away during this test
    e._timer.start()
    try:
        e._tick()
        now.ctx = IDLE
        left = time.monotonic()
        e._tick()  # the look that sees the app has gone
        assert e.active.name == "Edit"
        while e.active is not None and time.monotonic() - left < 5:
            app.processEvents()
            time.sleep(0.001)
        assert e.active is None and time.monotonic() - left >= 0.1  # on time, and not early either
    finally:
        e.stop()


def test_turning_a_rule_off_ends_it_at_once(engine):
    tick(engine, playing("Song A"))
    engine.rules[0].enabled = False
    tick(engine, playing("Song A"))
    assert engine.active is None and engine.live.override is None


def test_another_rule_takes_over_at_once(engine):
    engine.rules.append(Rule("YouTube", "title", "youtube", lighting="color", color="#ff0000"))
    tick(engine, playing("Song A"))
    tick(engine, context.Context(app="firefox", title="x - YouTube", pid=None, game=None, media=()))
    assert engine.active.name == "YouTube" and engine.live.override["color"] == "#ff0000"


def test_cover_art_colors_follow_the_album_playing(engine):
    engine.rules = [Rule("Spotify", "media", "spotify", lighting="art")]
    song = context.Context(app="spotify", title="x", pid=None, game=None, media=(
        context.Media("firefox", "Firefox", "Video", "", "", "", "Playing", "file:///tmp/thumb.png"),
        context.Media("spotify", "Spotify", "Song", "Band", "Album", "", "Playing", "https://i.scdn.co/image/a")))
    tick(engine, song)
    assert engine.live.override["art"] == "https://i.scdn.co/image/a"  # the album of the player it matched
    for _ in range(3):  # between two songs: the last album's colors stay
        tick(engine, IDLE)
    assert engine.live.override["art"] == "https://i.scdn.co/image/a"


def test_a_game_rule_takes_the_game_cover():
    from g502hub.rules import art_for
    game = context.Game(570, "Dota 2", 1, "/steam/570/header.jpg")
    ctx = context.Context(app="dota2", title="", pid=1, game=game, media=(
        context.Media("spotify", "Spotify", "Song", "", "", "", "Playing", "https://i.scdn.co/image/a"),))
    assert art_for(Rule("Dota", "game", "570", lighting="art"), ctx) == "/steam/570/header.jpg"
    assert art_for(Rule("Music", "app", "dota2", lighting="art"), ctx) == "https://i.scdn.co/image/a"


def window(name):
    return context.Context(app=name, title="", pid=None, game=None, media=())


def test_every_window_in_front_since_the_start_is_remembered(engine, monkeypatch):
    for n in range(30):
        tick(engine, window(f"app{n}"))
    assert engine.seen_apps == [f"app{n}" for n in range(29, 17, -1)]  # the menus still offer the 12 newest
    assert all(f"app{n}" in engine.seen_session for n in range(30))  # the editor's line knows them all
    tick(engine, window(""))  # a window without a class is nothing to remember
    tick(engine, window("  Org.KDE.Kate "))
    assert "" not in engine.seen_session and "org.kde.kate" in engine.seen_session  # as a rule compares them
    monkeypatch.setattr(rules_engine, "SEEN_SESSION", 40)  # and not without end
    tick(engine, window("app0"))  # in front again: among the newest once more
    for n in range(100, 138):
        tick(engine, window(f"app{n}"))
    assert len(engine.seen_session) == 40
    assert "app0" in engine.seen_session and "app137" in engine.seen_session and "app1" not in engine.seen_session
