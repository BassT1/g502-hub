"""The on-screen popup: DPI changes and profile changes each have their switch, and switching profile is
never shown as a DPI change."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QTranslator  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from g502hub import context, onboard, settings  # noqa: E402
from g502hub.gui import app as app_mod  # noqa: E402
from g502hub.gui import rules_engine, system  # noqa: E402
from g502hub.gui.pages.settings import SettingsPage  # noqa: E402
from g502hub.rules import Rule  # noqa: E402
from test_computer import HostG502, Rig  # noqa: E402


@pytest.fixture(autouse=True)
def shown(monkeypatch, tmp_path):
    """Every popup asked for. Nothing reaches the desktop, nor the real settings, profiles or backups."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "PATH", tmp_path / "g502-hub" / "settings.json")
    monkeypatch.setattr("g502hub.backup.save", lambda *a, **k: tmp_path / "backup.json")
    popups = []
    monkeypatch.setattr(system, "show_osd", lambda text, icon="input-mouse": popups.append(text))
    return popups


# ------------------------------------------------------------ which changes show it

@pytest.fixture
def change(shown):
    """change(active_key=..., dpi_index=...) -> the popups the window showed for that step."""
    profile = SimpleNamespace(label="Shooter", dpi=[800, 1600, 3200, 0, 0])
    state = SimpleNamespace(active_key=1, dpi_index=0, computer_id=None, just_switched=False,
                            profile=lambda: profile, name_of=lambda key: "Desk")
    window = SimpleNamespace(state=state, tr=lambda text: text)
    app_mod.MainWindow._show_osd(window)  # the first look: nothing to compare with

    def step(**to):
        vars(state).update(to)
        state.computer_id = state.active_key if isinstance(state.active_key, str) else None
        del shown[:]
        app_mod.MainWindow._show_osd(window)
        return list(shown)
    return step


def test_dpi_and_profile_changes_each_show_a_popup(change):
    assert change(dpi_index=1) == ["1600 DPI"]
    assert change(active_key=2) == ["Shooter  ·  slot 2"]
    assert change(active_key="c1234567") == ["Desk"]  # a profile on the computer has no slot
    assert change() == []  # nothing changed


def test_each_has_its_own_switch(change):
    settings.update(osd_profile=False)
    assert change(active_key=2) == [] and change(dpi_index=1) == ["1600 DPI"]
    settings.update(osd_profile=True, osd_dpi=False)
    assert change(active_key=3) == ["Shooter  ·  slot 3"] and change(dpi_index=2) == []
    settings.update(osd_profile=False)
    assert change(active_key="c1234567") == [] and change(dpi_index=1) == []


@pytest.mark.parametrize("saved, dpi, profile", [
    ({}, True, True),
    ({"osd": False}, False, False),  # the one switch there was before
    ({"osd": False, "osd_dpi": True}, True, False),
    ({"osd": True, "osd_profile": False}, True, False),
    ({"osd_dpi": False}, False, True),
    ({"osd": False, "osd_dpi": True, "osd_profile": True}, True, True)])
def test_a_switch_nobody_touched_follows_the_old_one(saved, dpi, profile):
    assert (system.osd_wanted("dpi", saved), system.osd_wanted("profile", saved)) == (dpi, profile)
    settings.update(**saved)
    assert (system.osd_wanted("dpi"), system.osd_wanted("profile")) == (dpi, profile)  # from the file


def test_a_settings_file_from_before_keeps_its_one_switch(change):
    settings.update(osd=False)
    assert change(dpi_index=1) == [] and change(active_key=2) == []
    settings.update(osd_dpi=True)
    assert change(dpi_index=2) == ["3200 DPI"] and change(active_key=3) == []
    assert settings.load() == {"osd": False, "osd_dpi": True}  # the old key is left as it was


def test_a_profile_switch_isnt_a_dpi_change(change):
    """A rule that switches profile with every app would still pop up "1600 DPI" each time."""
    settings.update(osd_profile=False)
    assert change(active_key=2, dpi_index=1) == []  # the new profile starts on another level
    assert change(dpi_index=2) == ["3200 DPI"]  # the DPI button, later
    settings.update(osd_profile=True, osd_dpi=False)
    assert change(active_key=1, dpi_index=0) == ["Shooter  ·  slot 1"]
    assert change(dpi_index=1) == []


def test_the_level_found_right_after_a_switch_is_the_switchs(change):
    assert change(active_key=2, just_switched=True) == ["Shooter  ·  slot 2"]
    assert change(dpi_index=1) == []  # the mouse wasn't on the level the app expected: no second popup
    assert change(dpi_index=2, just_switched=False) == ["3200 DPI"]


# ------------------------------------------------------------ the two switches in Settings

def page():
    return SettingsPage(MagicMock(), MagicMock(), MagicMock())


def texts(switch):
    return [label.text() for label in switch.parentWidget().findChildren(QLabel)]


def test_settings_has_a_switch_for_each():
    p = page()
    assert texts(p.osd_dpi) == ["Show DPI changes on screen", "Uses the KDE Plasma on-screen display."]
    assert texts(p.osd_profile) == ["Show profile changes on screen",
                                    "Also when a Games & apps rule switches the profile."]
    assert p.osd_dpi.isChecked() and p.osd_profile.isChecked()  # no settings file: both on
    p.osd_profile.click()
    assert settings.load() == {"osd_profile": False}
    again = page()
    assert again.osd_dpi.isChecked() and not again.osd_profile.isChecked()
    again.osd_dpi.click()
    again.osd_profile.click()
    assert settings.load() == {"osd_profile": True, "osd_dpi": False}


def test_the_two_switches_start_from_the_old_one():
    settings.update(osd=False)
    p = page()
    assert not p.osd_dpi.isChecked() and not p.osd_profile.isChecked()
    p.osd_dpi.click()
    assert settings.load() == {"osd": False, "osd_dpi": True}  # never written, never removed
    again = page()
    assert again.osd_dpi.isChecked() and not again.osd_profile.isChecked()


class Wordy(QTranslator):
    """Translations of the two rows that are far longer than any real one."""
    TEXTS = {
        "Show DPI changes on screen": "Изменения чувствительности датчика мыши показывать во всплывающем "
                                      "уведомлении на экране компьютера",
        "Show profile changes on screen": "Каждое переключение профиля мыши показывать во всплывающем "
                                          "уведомлении на экране компьютера",
        "Also when a Games & apps rule switches the profile.":
            "В том числе тогда, когда профиль переключает одно из правил, заданных в разделе «Игры и "
            "приложения», например при каждом переходе из одного окна в другое."}

    def translate(self, context, source, disambiguation=None, n=-1):
        return self.TEXTS.get(source)


def narrowest(p):
    """How narrow the page can get."""
    inner = p.center.widget()
    inner.layout().activate()  # as showing it does: until then the layout answers as it was before its cards
    return inner.minimumSizeHint().width()


def test_long_translations_of_the_two_rows_dont_widen_the_page():
    usual = narrowest(page())
    wordy = Wordy()
    QApplication.instance().installTranslator(wordy)
    try:
        p = page()
    finally:
        QApplication.instance().removeTranslator(wordy)
    assert texts(p.osd_dpi)[0] == Wordy.TEXTS["Show DPI changes on screen"]
    assert texts(p.osd_profile) == list(Wordy.TEXTS.values())[1:]
    # They wrap. 884: the smallest window, less the rail
    assert 400 < narrowest(p) == usual <= 980 - 96


# ------------------------------------------------------------ the real order, on a simulated mouse

class Hero(HostG502):
    """A HERO that starts a profile on that profile's default DPI level, as the real one does when it
    loads one (docs/protocol.md §3.6, device.reload_current_profile)."""

    def set_current_profile(self, sector):
        loads = sector != self.current  # selecting the one it's on does nothing
        super().set_current_profile(sector)
        if loads:
            self.dpi_index = onboard.Profile.decode(self.sectors[sector]).default_dpi_index


class Sticky(HostG502):
    """A mouse that stays on the DPI level it was on, whatever the new profile's default is: not what
    the app expects of it."""


@pytest.fixture(params=[Hero, Sticky])
def mouse(request, monkeypatch, shown):
    """The app's own state and device thread on a simulated mouse, and the window's popup on each of
    its steps. mouse.steps: (profile, DPI level) of every step the window was told about."""
    rig = Rig(QApplication.instance(), monkeypatch, request.param())
    s, rig.steps = rig.state, []
    window = SimpleNamespace(state=s, tr=lambda text: text)
    app_mod.MainWindow._show_osd(window)  # the first look: nothing to compare with
    s.activeChanged.connect(lambda: rig.steps.append((s.active_key, s.dpi_index)))
    s.activeChanged.connect(lambda: app_mod.MainWindow._show_osd(window))

    def poll():
        """What the timer does every 250 ms: ask the mouse which profile and DPI level it's on."""
        s._poll()
        rig.settle()
    rig.poll = poll
    yield rig
    rig.stop()


def switch(mouse, to):
    """Switch profile as the window, the tray or a rule does (None: turn the computer profile off), then
    let two polls go by. Returns the steps that made."""
    del mouse.steps[:]
    if to:
        mouse.state.activate(to)
    else:
        mouse.state.leave_computer()
    mouse.settle()
    mouse.poll()
    mouse.poll()
    return list(mouse.steps)


def test_a_switch_is_one_step_that_brings_its_dpi_level(mouse):
    """Slot 1 starts on level 1, slot 2 on level 2, and the two on the computer on level 1."""
    desk, game = mouse.add("Desk"), mouse.add("Game")
    if isinstance(mouse.dev, Sticky):
        # The app expected slot 2's own level, and the next poll found the mouse still on level 0
        assert switch(mouse, 2) == [(2, 2), (2, 0)]
        assert mouse.state.just_switched is False  # only that one poll
        return
    assert switch(mouse, 2) == [(2, 2)]
    assert switch(mouse, desk) == [(desk, 1)]  # with one on, no poll reads the level
    assert switch(mouse, game) == [(game, 1)]
    assert switch(mouse, 1) == [(1, 1)]  # from the computer's to a slot: the level is read with the switch
    assert switch(mouse, desk) == [(desk, 1)]
    assert switch(mouse, None) == [(1, 1)]
    assert switch(mouse, 2) == [(2, 2)]
    mouse.dev.dpi_index = 3  # the DPI button on the mouse
    mouse.poll()
    assert mouse.steps == [(2, 2), (2, 3)]


def test_the_level_the_mouse_lands_on_isnt_a_dpi_change(mouse, shown):
    """With profile popups off and DPI popups on, switching shows nothing, whatever level the mouse
    turns out to be on; the DPI button still does."""
    settings.update(osd_profile=False)
    s, dev = mouse.state, mouse.dev
    switch(mouse, 2)
    assert shown == []
    dev.dpi_index = 1
    mouse.poll()
    assert shown == ["800 DPI"]  # slot 2's second level
    desk = mouse.add("Desk")
    switch(mouse, desk)
    s.dpi_button("up")  # on a computer profile the app changes the level itself
    assert shown == ["800 DPI", "3200 DPI"]
    del shown[:]
    s.leave_computer()
    mouse.settle()
    assert s.just_switched and shown == []
    dev.dpi_index = 3  # not the level it said it was on when it came back
    mouse.poll()
    assert (s.active_key, s.dpi_index) == (2, 3) and shown == []
    dev.dpi_index = 0
    mouse.poll()
    assert shown == ["400 DPI"]


def test_a_poll_already_on_its_way_says_nothing_about_the_switch(mouse, shown):
    settings.update(osd_profile=False)
    s = mouse.state
    s._poll()  # asked just before the switch: its answer is about the profile being left
    s.activate(2)
    mouse.settle()
    assert s.just_switched and mouse.steps == [(2, 2)]
    mouse.poll()  # the first one that reads the mouse on its new profile
    assert not s.just_switched and shown == []
    assert mouse.steps[1:] == ([(2, 0)] if isinstance(mouse.dev, Sticky) else [])


def test_a_dpi_button_right_after_switching_to_a_computer_profile_shows(mouse, shown):
    settings.update(osd_profile=False)
    s, desk = mouse.state, mouse.add("Desk")
    s.activate(2)
    mouse.settle()
    assert s.just_switched  # no poll has read the mouse since
    s.activate(desk)  # and none will: the mouse leaves its own profiles
    mouse.settle()
    s.dpi_button("up")
    mouse.settle()
    assert not s.just_switched and shown == ["3200 DPI"]


KATE, GAME, DESKTOP = ("kate", "eldenring", "plasmashell")


def test_rules_that_switch_profile_show_no_dpi_popup(mouse, shown, monkeypatch):
    """Apps coming to the front and leaving, each with its rule: one for a slot, one for a profile on
    the computer. From the usual profile to each, from one to the other and back, with the usual
    profile first a slot and then one on the computer."""
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(rules_engine, "time", SimpleNamespace(monotonic=lambda: clock.now))
    engine = rules_engine.RulesEngine(mouse.state, SimpleNamespace(override=None, set_override=lambda spec: None))
    engine.watcher = SimpleNamespace(current=lambda: engine.ctx)
    game, desk = mouse.add("Game"), mouse.add("Desk")
    engine.rules = [Rule("Editor", "app", KATE, slot=2), Rule("Game", "app", GAME, profile=game)]

    def front(app):
        engine.ctx = context.Context(app=app, title="", pid=1, game=None, media=())
        for _ in range(2):  # the second look is after any wait a rule gets before it ends
            clock.now += 5
            engine._tick()
            mouse.settle()
        mouse.poll()

    def tour():
        """Where the mouse went, and the popups that showed."""
        del shown[:], mouse.steps[:]
        for app in (KATE, DESKTOP, GAME, KATE, GAME, DESKTOP):
            front(app)
        keys = [key for key, _ in mouse.steps]
        if isinstance(mouse.dev, Hero):
            assert len(keys) == 6  # one step for each switch
        return [k for n, k in enumerate(keys) if n == 0 or k != keys[n - 1]], list(shown)

    settings.update(osd_profile=False)
    assert tour() == ([2, 1, game, 2, game, 1], [])
    mouse.dev.dpi_index = 3  # the DPI button, back on slot 1
    mouse.poll()
    assert shown == ["6400 DPI"]
    mouse.turn_on(desk)
    assert tour() == ([2, desk, game, 2, game, desk], [])
    mouse.state.dpi_button("up")
    mouse.settle()
    assert shown == ["3200 DPI"]
    settings.update(osd_profile=True, osd_dpi=False)
    slot2 = "Profile 2  ·  slot 2"
    assert tour() == ([2, desk, game, 2, game, desk], [slot2, "Desk", "Game", slot2, "Game", "Desk"])
    mouse.state.dpi_button("up")
    mouse.settle()
    assert shown[6:] == []
