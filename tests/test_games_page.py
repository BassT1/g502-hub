"""The Games & apps page: what's happening now, rule cards, the editor."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QObject, Signal  # noqa: E402
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel, QMainWindow,  # noqa: E402
                               QWidget)

from g502hub import apps, context, settings  # noqa: E402
from g502hub.gui import app as app_mod, system  # noqa: E402
from g502hub.gui.pages import games  # noqa: E402
from g502hub.gui.pages.games import GamesPage, RuleCard  # noqa: E402
from g502hub.gui.rules_engine import RulesEngine  # noqa: E402
from g502hub.rules import Rule  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, tmp_path):
    """No test here reads this computer's programs or games, asks its KWin for a click, opens a file
    dialog, shows a popup or writes the real settings. What was asked of KWin is the fixture's value."""
    asked = []
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(apps, "scan", lambda **kw: [])
    monkeypatch.setattr(context, "installed_games", lambda: [])
    monkeypatch.setattr(system, "pick_window", lambda done, **kw: asked.append(done))
    monkeypatch.setattr(system, "show_osd", lambda *a, **kw: False)
    monkeypatch.setattr(games.QFileDialog, "getOpenFileName", lambda *a, **kw: ("", ""))
    return asked


def page_with(rules, ctx=None, active=None, grace_s=1.0, seen=()):
    engine = MagicMock(seen_media=[], seen_apps=list(seen), seen_session=set(seen), rules=rules, error=None,
                       context=ctx, active=active, grace_s=grace_s)
    engine.watcher.errors, engine.watcher.only_on_plasma, engine.watcher.no_dbus_fast = {}, False, False
    state = MagicMock(connected=True, zones=[1, 2], profiles=[MagicMock()] * 5)
    page = GamesPage(state, MagicMock(), MagicMock(), engine)
    page.panel.show()  # out of sight it doesn't follow the engine
    page.refresh()
    return page, engine


def test_right_now_names_whats_playing_once(app):
    youtube = Rule("YouTube", "media", "youtube", lighting="color", color="#ff1e1e")
    ctx = context.Context(app="firefox", title="Song - YouTube", pid=None, game=None, media=(context.Media(
        player="x", identity="Firefox", title="Song", artist="", album="", url="", status="Playing"),))
    page, _ = page_with([youtube], ctx, youtube)
    assert page.now_title.text() == "Song"
    assert page.now.text().splitlines() == ["Playing in Firefox · YouTube"]  # where, then the rule on it


def test_it_says_when_this_desktop_hides_its_windows(app):
    page, engine = page_with([], context.Context(app="", title="", pid=None, game=None, media=()))
    engine.watcher.errors = {"kwin": "RuntimeError: org.freedesktop.DBus.Error.ServiceUnknown: no org.kde.KWin"}
    engine.watcher.only_on_plasma = True
    page.refresh()
    assert "KDE Plasma" in page.now.text() and "ServiceUnknown" not in page.now.text()
    for trigger in ("app", "title", "media", "game"):
        page.edit(Rule("New", trigger, "any"), new=True)
        assert ("KDE Plasma" in page.value_hint.text()) == (trigger in ("app", "title"))
    engine.watcher.errors, engine.watcher.only_on_plasma = {"kwin": "RuntimeError: KWin refused"}, False
    page.refresh()
    assert "KWin refused" in page.now.text()  # on Plasma, what really went wrong


def test_it_says_how_to_get_dbus_fast(app):
    page, engine = page_with([], context.Context(app="", title="", pid=None, game=None, media=()))
    engine.watcher.errors = {"dbus": "ModuleNotFoundError: No module named 'dbus_fast'"}
    engine.watcher.no_dbus_fast = True
    page.refresh()
    package = "python-dbus-fast".replace("-", "\u2011")  # hyphens that don't break the name over two lines
    assert package in page.now.text() and "ModuleNotFoundError" not in page.now.text()
    for trigger in ("app", "title", "media", "game"):
        page.edit(Rule("New", trigger, "any"), new=True)
        assert (package in page.value_hint.text()) == (trigger != "game")  # Steam's are found without
    engine.watcher.errors, engine.watcher.no_dbus_fast = {"dbus": "ConnectionRefusedError: no bus"}, False
    page.refresh()
    assert "no bus" in page.now.text()


def test_a_rule_card_opens_its_rule_and_the_editor_can_delete_it(app):
    rule = Rule("Anime", "media", "one piece", lighting="breathing", color="#ff8a00")
    page, engine = page_with([rule])
    card = next(page.rule_list.itemAt(i).widget() for i in range(page.rule_list.count())
                if isinstance(page.rule_list.itemAt(i).widget(), RuleCard))
    from PySide6.QtCore import QPointF, Qt, QEvent
    from PySide6.QtGui import QMouseEvent
    card.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(5, 5), QPointF(5, 5),
                                       Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert page.pages.currentIndex() == 1 and page.name.text() == "Anime" and not page.delete_btn.isHidden()
    page.delete_btn.click()
    engine.remove.assert_called_once_with(rule.id)
    assert page.pages.currentIndex() == 0


def test_a_new_rule_has_nothing_to_delete(app):
    page, _ = page_with([])
    page.edit(Rule("New rule", "media", ""), new=True)
    assert page.delete_btn.isHidden()


def test_rules_are_described_in_the_window_language(app):
    from g502hub.gui import labels
    from g502hub.rules import ANY_GAME, Rule
    assert labels.rule_trigger(Rule("a", "game", ANY_GAME)) == "While any game is running"
    assert labels.rule_trigger(Rule("a", "game", "570"), {"570": "Dota 2"}) == "While Dota 2 is running"
    assert labels.rule_trigger(Rule("a", "game", "42")) == "While Steam app 42 is running"
    assert labels.rule_trigger(Rule("a", "media", "youtube")) == "While playing media contains “youtube”"
    assert labels.rule_action(Rule("a", "media", "x", lighting="color", color="#ff0000", slot=2)) == \
        "Color #ff0000, profile slot 2"
    assert labels.rule_action(Rule("a", "media", "x", slot=3)) == "Profile slot 3"
    assert labels.rule_action(Rule("a", "media", "x", lighting="audio")) == "Audio visualizer"
    assert labels.rule_action(Rule("a", "media", "x")) == "Nothing yet"


def test_right_now_shows_the_picture_of_what_plays(app, tmp_path):
    from PySide6.QtGui import QColor, QIcon, QImage
    from g502hub.gui.pages.games import Cover, app_icon
    art = QImage(120, 90, QImage.Format.Format_RGB32)
    art.fill(QColor("#22aa66"))
    path = tmp_path / "artwork.png"
    art.save(str(path))
    cover = Cover()
    cover.show_art(f"file://{path}")
    assert cover.image is not None and not cover.grab().isNull()
    cover.show_art(str(path))  # a plain path works too
    assert cover.image is not None
    icon = QIcon(str(path))
    cover.show_art("", icon)  # no picture: the player's icon on a tile
    assert cover.image is None and cover.icon is icon
    cover.show_art(f"file://{tmp_path}/gone.png", icon)  # a picture that's gone: the icon still
    assert cover.image is None and cover.icon is icon
    cover.show_icon(None)  # nothing at all: the colored tile
    assert cover.image is None and cover.icon is None and not cover.grab().isNull()
    assert app_icon("") is None


def test_right_now_takes_the_cover_of_whats_playing(app, tmp_path):
    from PySide6.QtGui import QColor, QImage
    art = QImage(64, 64, QImage.Format.Format_RGB32)
    art.fill(QColor("#ff0000"))
    art.save(str(tmp_path / "a.png"))
    ctx = context.Context(app="firefox", title="Song - YouTube", pid=None, game=None, media=(context.Media(
        player="x", identity="Firefox", title="Song", artist="", album="", url="", status="Playing",
        art=f"file://{tmp_path}/a.png"),))
    page, _ = page_with([], ctx, None)
    assert page.cover.image is not None and not page.cover.isHidden()


def test_the_wait_before_switching_back_is_set_with_a_slider(app):
    page, engine = page_with([])
    row = page.grace
    assert row.slider.value() == 10 and row.value_label.text() == "1 s"
    assert (row.slider.minimum(), row.slider.maximum()) == (0, 30)  # none to 3 s, in tenths
    engine.set_grace.assert_not_called()  # showing the page sets nothing
    row.slider.setValue(0)  # as the keyboard or a click on the groove does: it's saved
    engine.set_grace.assert_called_with(0.0)
    assert row.value_label.text() == "0 ms"
    row.slider.setSliderDown(True)  # while dragging the engine has it, the file doesn't yet
    row.slider.setValue(25)
    engine.set_grace.assert_called_with(2.5, save=False)
    assert row.value_label.text() == "2.5 s"
    row.slider.setSliderDown(False)  # let go: saved
    engine.set_grace.assert_called_with(2.5)
    page, _ = page_with([], grace_s=0.4)
    assert page.grace.slider.value() == 4 and page.grace.value_label.text() == "400 ms"
    page, _ = page_with([], grace_s=0.0)
    assert page.grace.slider.value() == 0 and page.grace.value_label.text() == "0 ms"
    page, _ = page_with([Rule("Edit", "app", "kate", slot=3)], grace_s=3.0)
    assert page.grace.slider.value() == 30 and page.grace.value_label.text() == "3 s"
    assert page.pages.pages[0].isAncestorOf(page.grace)  # with the list of rules, not in a rule's editor


def test_the_slider_sets_the_engines_wait_and_keeps_it(app, monkeypatch, tmp_path):
    from g502hub import settings
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")

    def page():
        engine = RulesEngine(MagicMock(connected=True, heading_key=1), MagicMock())
        state = MagicMock(connected=True, zones=[1, 2], profiles=[MagicMock()] * 5)
        return GamesPage(state, MagicMock(), MagicMock(), engine), engine
    p, engine = page()
    assert p.grace.slider.value() == 10 and engine.grace_s == 1.0  # nobody chose yet: a second
    p.grace.slider.setSliderDown(True)
    p.grace.slider.setValue(3)
    assert engine.grace_s == 0.3 and not settings.PATH.exists()  # dragging: at once, and nothing written
    p.grace.slider.setSliderDown(False)
    assert settings.load() == {"rule_grace_s": 0.3}
    p, engine = page()  # the app started again
    assert engine.grace_s == 0.3 and p.grace.slider.value() == 3 and p.grace.value_label.text() == "300 ms"
    p.grace.slider.setValue(0)
    assert engine.grace_s == 0.0 and settings.load() == {"rule_grace_s": 0.0}


def test_the_wheel_over_the_wait_scrolls_the_page_and_changes_nothing(app, monkeypatch, tmp_path):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    settings.update(osd=False, rule_grace_s=0)  # the wait set to none, for a button that closes windows
    engine = RulesEngine(MagicMock(connected=True, heading_key=1), MagicMock())
    state = MagicMock(connected=True, zones=[1, 2], profiles=[MagicMock()] * 5)
    page = GamesPage(state, MagicMock(), MagicMock(), engine)
    slider = page.grace.slider
    assert engine.grace_s == 0.0 and slider.value() == 0
    before = settings.PATH.read_bytes()
    for turn in (120, 120, 120, 15, -120):  # notches up, a touchpad's small step, a notch down
        at = QPointF(slider.width() / 2, slider.height() / 2)
        event = QWheelEvent(at, QPointF(slider.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, turn),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,
                            False)
        QApplication.sendEvent(slider, event)
        assert not event.isAccepted()  # left to the page, which scrolls
        assert (slider.value(), engine.grace_s, page.grace.value_label.text()) == (0, 0.0, "0 ms")
        assert settings.PATH.read_bytes() == before  # and nothing was saved


def test_the_page_says_what_the_engine_does(app):
    from g502hub.gui import rules_engine
    page, _ = page_with([])
    assert "three times a second" in page.grace.toolTip() and "0.3 s" in page.grace.toolTip()
    assert rules_engine.TICK_MS == 300
    assert "Media rules always wait 3 seconds" in page.grace_hint.text() and rules_engine.MEDIA_GRACE_S == 3.0
    # it is the rule going off that waits, never the rule coming on; and no word that could be read as the popup
    assert "comes on without waiting" in page.grace_hint.text() and "notification" not in page.grace_hint.text()


def test_a_long_name_for_the_wait_doesnt_widen_the_panel(app):
    from PySide6.QtCore import QTranslator
    from g502hub.gui import theme
    from g502hub.gui.app import PANEL_WIDTH
    long = {("GamesPage", "Wait before switching back"): "Задержка перед возвратом к прежнему профилю",
            ("GamesPage", "How long a rule"): "Wartezeit, Benachrichtigung, Zurückschalten, Medienregeln. " * 6,
            ("GamesPage", "A short wait keeps"): "Etwa dreimal pro Sekunde, deshalb bis zu 0,3 s länger. " * 3,
            ("Labels", "{seconds} s"): "{seconds} секунды"}

    class Long(QTranslator):  # every new text goes through tr(), under the page's name
        def translate(self, context, source, disambiguation=None, n=-1):
            return next((text for (where, start), text in long.items()
                         if where == context and source.startswith(start)), source)

    translator = Long()
    app.installTranslator(translator)
    try:
        page, _ = page_with([Rule("Edit", "app", "kate", slot=3)], grace_s=2.5)
    finally:
        app.removeTranslator(translator)
    page.panel.setStyleSheet(theme.STYLESHEET)  # the fonts the window has
    assert page.grace.findChild(QLabel, "Heading").text() == "ЗАДЕРЖКА ПЕРЕД ВОЗВРАТОМ К ПРЕЖНЕМУ ПРОФИЛЮ"
    assert page.grace.value_label.text() == "2.5 секунды"
    assert page.grace_hint.text().startswith("Wartezeit") and page.grace.toolTip().startswith("Etwa dreimal")
    assert page.grace.minimumSizeHint().width() <= PANEL_WIDTH - 64  # the panel less its margins
    assert page.panel.widget().minimumSizeHint().width() <= PANEL_WIDTH


# ------------------------------------------------------------ choosing a program

KATE = apps.App("org.kde.kate", "Kate", "Advanced Text Editor", "", "kate", ("org.kde.kate", "kate"))
DISCORD = apps.App("com.discordapp.Discord", "Discord", "Chat", "", "discord", ("com.discordapp.discord", "discord"),
                   wmclass="discord")
DOTA = apps.App("Dota 2", "Dota 2", classes=("steam_app_570",), steam_appid="570")
HTOP = apps.App("htop", "Htop", "Process Viewer", program="htop", classes=("htop",), terminal=True)
PROGRAMS = [DISCORD, DOTA, HTOP, KATE]
NOT_SEEN = "Not seen yet. Open {name} once and come back: this line then tells you whether the rule matches."
SEEN = "{name} has been in front since G502 Hub started. The rule matches."
IN_FRONT = "{name} is in front right now. The rule matches."
CANT_TELL = ("G502 Hub can't tell from this file what its window is called. Open the program once, then pick it "
             "from “Recently in front”.")
ALSO = "Also matches windows called {names}."
SHARED = "Other programs' windows are called {name} too. The rule is on for all of them."
CLICKED = "You clicked a window of {name}. The rule matches."


def window(name):
    return context.Context(app=name, title="", pid=None, game=None, media=())


def picker(monkeypatch, programs=PROGRAMS, **how):
    """The page with "+ New rule > For a program…" chosen: the picker, for a new rule."""
    monkeypatch.setattr(apps, "scan", lambda **kw: list(programs))
    page, engine = page_with([], **how)
    page._fill_add_menu()
    next(a for a in page.add_menu.actions() if a.text() == "For a program…").trigger()
    return page, engine


def row(rows, name):
    return next(b for b in rows.group.buttons() if b.text() == name)


def shown(rows):
    return [b.text() for b in rows.group.buttons() if not b.isHidden()]


def browse(monkeypatch, page, path):
    monkeypatch.setattr(games.QFileDialog, "getOpenFileName", lambda *a, **kw: (str(path), ""))
    page.browse_btn.click()


def program_file(path, text="#!/bin/sh\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def test_a_program_is_chosen_from_the_installed_ones(app, monkeypatch):
    page, engine = picker(monkeypatch)
    assert page.pages.currentIndex() == 2 and page.editing.trigger == "app" and page.editing_new
    assert shown(page.installed_list) == ["Discord", "Dota 2", "Kate"]  # not Htop: its window is the terminal's
    assert row(page.installed_list, "Kate").hint == "org.kde.kate"  # the window class, in faint text
    row(page.installed_list, "Kate").click()
    assert page.pages.currentIndex() == 1  # back in the editor, with the program in the rule
    assert (page.name.text(), page.value.text(), page.editing.also) == ("Kate", "org.kde.kate", ["kate"])
    assert not page.choose_btn.isHidden() and page.value_hint.text() == NOT_SEEN.format(name="Kate")
    page._save()
    rule = engine.add.call_args.args[0]
    assert (rule.name, rule.trigger, rule.value, rule.also) == ("Kate", "app", "org.kde.kate", ["kate"])
    assert rule.matches(window("org.kde.kate")) and rule.matches(window("kate"))  # on Wayland and under X11
    assert page.pages.currentIndex() == 0


def test_going_back_from_the_picker_changes_nothing(app, monkeypatch):
    page, engine = picker(monkeypatch)
    page.back_btn.click()
    assert page.pages.currentIndex() == 1 and page.name.text() == "New rule" and page.value.text() == ""
    assert page.editing.also == [] and page.value_hint.text() == "Choose a program, or type its window class."
    page._save()  # nothing to look for yet
    engine.add.assert_not_called()


def test_a_rule_keeps_its_own_name_and_a_seen_window_goes_first(app, monkeypatch):
    monkeypatch.setattr(apps, "scan", lambda **kw: list(PROGRAMS))
    mine = Rule("Writing", "app", "org.kde.kate", slot=2, also=["kate"])
    page, engine = page_with([mine], seen=["discord"])
    page.edit(mine)
    page.choose_btn.click()
    assert row(page.installed_list, "Kate").isChecked() and not row(page.installed_list, "Discord").isChecked()
    row(page.installed_list, "Discord").click()
    # Discord's window was in front as "discord": that name is proven, so it's the one the rule shows
    assert (page.name.text(), page.value.text(), page.editing.also) == ("Writing", "discord", ["com.discordapp.discord"])
    assert page.value_hint.text() == SEEN.format(name="Discord")
    page._save()
    saved = engine.update.call_args.args[0]
    assert (saved.id, saved.name, saved.value, saved.also) == (mine.id, "Writing", "discord", ["com.discordapp.discord"])
    for name in ("org.kde.kate", "New rule", "Rule", ""):  # names nobody chose give way to the program's
        page.edit(Rule(name, "app", "org.kde.kate"), new=True)
        page.choose_btn.click()
        row(page.installed_list, "Kate").click()
        assert page.name.text() == "Kate"
        page.choose_btn.click()
        row(page.installed_list, "Discord").click()
        assert page.name.text() == "Discord"  # and so does the name the last choice gave it


def test_typing_over_a_chosen_program_drops_its_other_names(app, monkeypatch):
    monkeypatch.setattr(apps, "scan", lambda **kw: list(PROGRAMS))
    mine = Rule("Writing", "app", "org.kde.kate", slot=2, also=["kate"])
    page, engine = page_with([mine])

    def saved():
        page._save()
        rule = engine.update.call_args.args[0]
        return rule.trigger, rule.value, rule.also

    page.edit(mine)
    page.name.setText("Notes")  # the field left alone: the other names stay
    assert saved() == ("app", "org.kde.kate", ["kate"])
    page.edit(mine)
    page.value.setText("mpv")
    assert page.value_hint.text() == NOT_SEEN.format(name="mpv")
    assert saved() == ("app", "mpv", [])
    page.edit(mine)
    page.recent.addItem("vlc", "vlc")  # picked from "Recently seen…"
    page.recent.activated.emit(page.recent.count() - 1)
    assert saved() == ("app", "vlc", [])
    page.edit(mine)
    page.recent.addItem("Org.KDE.Kate", " Org.KDE.Kate ")  # the same program from "Recently seen…", whatever
    page.recent.activated.emit(page.recent.count() - 1)  # the case: they're still that name's
    assert saved() == ("app", "Org.KDE.Kate", ["kate"])
    page.edit(mine)
    page.trigger.set_value("title")  # another kind of rule has no use for them
    page.trigger.changed.emit("title")
    assert page.choose_btn.isHidden()  # and no programs to choose from
    assert saved() == ("title", "org.kde.kate", [])
    page.edit(mine)
    page.choose_btn.click()
    row(page.installed_list, "Discord").click()
    page.value.setText("discord")  # the name of its other window, typed: alone
    assert saved() == ("app", "discord", [])


def test_a_programs_other_window_names_are_shown_and_go_once_the_field_is_typed_in(app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from g502hub.gui import theme
    from g502hub.gui.app import PANEL_WIDTH
    page, engine = picker(monkeypatch)
    assert page.also_hint.isHidden()
    row(page.installed_list, "Discord").click()
    assert (page.value.text(), page.editing.also) == ("com.discordapp.discord", ["discord"])
    # nothing the rule looks for is hidden: the second name stands under the first
    assert not page.also_hint.isHidden() and page.also_hint.text() == ALSO.format(names="discord")
    QTest.keyClicks(page.value, "x")  # typed in: the rule looks for what the field says, and nothing else
    assert page.value.text() == "xcom.discordapp.discord" and page.also_hint.isHidden()
    QTest.keyClick(page.value, Qt.Key.Key_Backspace)  # also when the same name stands there again
    assert page.value.text() == "com.discordapp.discord" and page.also_hint.isHidden()
    page._save()
    rule = engine.add.call_args.args[0]
    assert (rule.value, rule.also) == ("com.discordapp.discord", [])
    assert rule.matches(window("com.discordapp.discord")) and not rule.matches(window("discord"))

    mine = Rule("Writing", "app", "org.kde.kate", slot=2, also=["kate", "Kate-Editor"])
    page.edit(mine)  # a rule that has them says so each time it's opened
    assert not page.also_hint.isHidden() and page.also_hint.text() == ALSO.format(names="kate, kate-editor")
    page.value.setText("mpv")  # another program from "Recently seen…": not its names
    assert page.also_hint.isHidden()
    page.value.setText("org.kde.kate")
    assert not page.also_hint.isHidden()
    page.trigger.set_value("title")  # only a rule for an app has them
    page.trigger.changed.emit("title")
    assert page.also_hint.isHidden()
    page.trigger.set_value("app")
    page.trigger.changed.emit("app")
    assert not page.also_hint.isHidden()
    page._save()  # the field left alone: the saved rule has what the line said
    assert engine.update.call_args.args[0].also == ["kate", "Kate-Editor"]
    page.edit(mine)
    QTest.keyClick(page.value, Qt.Key.Key_Space)  # a key that changes nothing a rule compares: typed all the same
    assert page.also_hint.isHidden()
    page._save()
    assert (engine.update.call_args.args[0].value, engine.update.call_args.args[0].also) == ("org.kde.kate", [])
    page.edit(mine)
    QTest.keyClicks(page.value, "x")
    page.choose_btn.click()  # chosen again: its names come with it again
    row(page.installed_list, "Kate").click()
    assert page.also_hint.text() == ALSO.format(names="kate") and not page.also_hint.isHidden()
    page.edit(Rule("Plain", "app", "mpv"))
    assert page.also_hint.isHidden()
    page.edit(Rule("Game", "game", "570", also=["kate"]))
    assert page.also_hint.isHidden()

    long = Rule("Long", "app", "tool", also=["com.example." + "x" * 60, "short"])  # no spaces to wrap at
    page.panel.setStyleSheet(theme.STYLESHEET)  # the fonts the window has
    page.edit(long)
    assert page.also_hint.text() == ALSO.format(names="com.example." + "x" * 27 + "…, short")
    assert page.also_hint.toolTip() == "com.example." + "x" * 60 + ", short"  # whole here
    assert page.pages.pages[1].minimumSizeHint().width() <= PANEL_WIDTH - 64
    page.edit(Rule("Markup", "app", "tool", also=["<b>bold</b>"]))  # a name from a file shows as it's written
    assert page.also_hint.textFormat() == Qt.TextFormat.PlainText and "<b>bold</b>" in page.also_hint.text()


def test_the_line_under_the_app_says_whether_its_window_was_seen(app, monkeypatch):
    page, engine = picker(monkeypatch, ctx=window("g502-hub"))
    row(page.installed_list, "Kate").click()
    assert page.value_hint.text() == NOT_SEEN.format(name="Kate")  # which doesn't say the rule is wrong
    engine.seen_session = {"kate"}  # its X11 window was in front: the rule's other name counts
    page._engine_changed()
    assert page.value_hint.text() == SEEN.format(name="Kate")
    engine.context = window("org.kde.kate")
    page._engine_changed()
    assert page.value_hint.text() == IN_FRONT.format(name="Kate")
    page.value.setText("mpv")  # typed: only what the field says counts now
    assert page.value_hint.text() == NOT_SEEN.format(name="mpv")
    engine.seen_apps = ["MPV"]
    page._engine_changed()
    assert page.value_hint.text() == SEEN.format(name="mpv")
    engine.context = window("mpv")
    page._engine_changed()
    assert page.value_hint.text() == IN_FRONT.format(name="mpv")
    page.value.setText("discord")  # a typed name the installed programs know is called by its program's
    assert page.value_hint.text() == NOT_SEEN.format(name="Discord")
    page.value.setText("some.exe")  # a Windows program, wherever the name came from
    assert page.value_hint.text().startswith("Matches a Windows program started with Wine.")
    page.value.setText("")
    assert page.value_hint.text() == "Choose a program, or type its window class."
    page._save()
    assert page.value_hint.text() == "Type what to look for first."
    page._engine_changed()  # another window in front doesn't wipe what's wrong
    assert page.value_hint.text() == "Type what to look for first."
    page.value.setText("k")
    assert page.value_hint.text() == NOT_SEEN.format(name="k")
    page.trigger.set_value("media")  # only an app has this line
    page.trigger.changed.emit("media")
    media = page.value_hint.text()
    page._engine_changed()
    assert page.value_hint.text() == media and "playing" in media
    page.trigger.set_value("app")
    page.trigger.changed.emit("app")
    engine.watcher.only_on_plasma = True  # where no rule for an app can work, it says that instead
    page._engine_changed()
    assert "KDE Plasma" in page.value_hint.text()


def test_the_line_follows_what_the_engine_sees(app, monkeypatch):
    monkeypatch.setattr(apps, "scan", lambda **kw: [KATE])
    engine = RulesEngine(MagicMock(connected=True, heading_key=1), MagicMock())
    front = SimpleNamespace(now=window("g502-hub"))
    engine.watcher = SimpleNamespace(current=lambda: front.now, errors={}, only_on_plasma=False, no_dbus_fast=False)
    page = GamesPage(MagicMock(connected=True, zones=[1, 2], profiles=[MagicMock()] * 5), MagicMock(), MagicMock(),
                     engine)
    page.panel.show()

    def see(name):
        front.now = window(name)
        engine._tick()  # which says `changed`, as the running app does three times a second

    see("g502-hub")
    page._new_for_program()
    row(page.installed_list, "Kate").click()
    assert page.value_hint.text() == NOT_SEEN.format(name="Kate")
    see("kate")
    assert page.value_hint.text() == IN_FRONT.format(name="Kate")
    for n in range(20):  # long ago by now: no longer among the few the menus offer
        see(f"other{n}")
    see("g502-hub")
    assert "kate" not in engine.seen_apps and page.value_hint.text() == SEEN.format(name="Kate")


def test_the_search_finds_a_program_by_name_class_or_kind(app, monkeypatch):
    page, _ = picker(monkeypatch, seen=["org.kde.kate", "steam_app_default"])
    rows = page.installed_list
    assert shown(page.recent_list) == ["Kate", "steam_app_default"] and shown(rows) == ["Discord", "Dota 2", "Kate"]
    assert page.search.placeholderText() == "Search your programs" and page.no_program.isHidden()
    page.search.setText("disc")  # a name
    assert shown(rows) == ["Discord"] and shown(page.recent_list) == []
    assert page.recent_heading.isHidden() and not page.installed_heading.isHidden()
    page.search.setText("ORG.KDE")  # a window class
    assert shown(rows) == ["Kate"] and shown(page.recent_list) == ["Kate"] and not page.recent_heading.isHidden()
    page.search.setText("text editor")  # what kind of program it is
    assert shown(rows) == ["Kate"]
    page.search.setText("steam_app")
    assert shown(rows) == ["Dota 2"] and shown(page.recent_list) == ["steam_app_default"]
    page.search.setText("zzz")
    assert shown(rows) == [] and shown(page.recent_list) == []
    assert page.recent_heading.isHidden() and page.installed_heading.isHidden() and not page.no_program.isHidden()
    assert page.no_program.text() == "No program matches. Open it once, then look under “Recently in front”."
    page.search.setText("")
    assert shown(rows) == ["Discord", "Dota 2", "Kate"] and page.no_program.isHidden()
    assert page.installed_list is rows  # the rows are hidden and shown, not made again
    page.search.setText("disc")
    page.back_btn.click()
    page.choose_btn.click()
    assert page.search.text() == "" and shown(rows) == ["Discord", "Dota 2", "Kate"]  # opened afresh


def test_recently_in_front_lists_what_was_seen_but_not_g502_hub(app, monkeypatch):
    page, engine = picker(monkeypatch, seen=["g502-hub", "discord", "steam_app_default"])
    assert [(b.text(), b.hint) for b in page.recent_list.group.buttons()] == [
        ("Discord", "discord"), ("steam_app_default", "")]  # a program's name where a launcher has that window
    recent = page.recent_list
    page._engine_changed()
    assert page.recent_list is recent  # nothing new was in front: the rows stay as they are
    page.search.setText("kate")
    engine.seen_apps.insert(0, "org.kde.kate")  # opened meanwhile, as the page tells people to
    page._engine_changed()
    assert shown(page.recent_list) == ["Kate"] and page.recent_list is not recent  # and the search still holds
    page.search.setText("")
    row(page.recent_list, "Discord").click()
    assert (page.name.text(), page.value.text(), page.editing.also) == ("Discord", "discord", ["com.discordapp.discord"])
    assert page.value_hint.text() == SEEN.format(name="Discord")
    page.choose_btn.click()
    assert row(page.recent_list, "Discord").isChecked()  # what the rule has now
    row(page.recent_list, "steam_app_default").click()  # a window no launcher knows: its class, as seen
    assert (page.name.text(), page.value.text(), page.editing.also) == ("steam_app_default", "steam_app_default", [])


def test_programs_are_named_in_the_apps_language_and_read_when_the_picker_opens(app, monkeypatch):
    asked, found = [], [KATE]
    monkeypatch.setattr(apps, "scan", lambda **kw: asked.append(kw) or list(found))
    settings.update(language="de")
    page, _ = page_with([Rule("Edit", "app", "kate")])
    page.edit(page.engine.rules[0])
    assert asked == []  # neither the page nor the editor reads them
    page.choose_btn.click()
    assert asked == [{"language": "de"}]  # the app's own language, whatever the system's is
    rows = page.installed_list
    page.back_btn.click()
    page.choose_btn.click()
    assert len(asked) == 2 and page.installed_list is rows  # read again, and nothing new: the rows are kept
    found.insert(0, DISCORD)  # installed meanwhile
    page.back_btn.click()
    page.choose_btn.click()
    assert shown(page.installed_list) == ["Discord", "Kate"] and page.installed_list is not rows


def test_a_steam_game_chosen_as_a_program_becomes_a_game_rule(app, monkeypatch):
    page, engine = picker(monkeypatch)
    row(page.installed_list, "Dota 2").click()
    assert page.pages.currentIndex() == 1 and page.trigger.value() == "game"
    assert page.game_box.currentData() == "570" and page.game_box.currentText() == "Dota 2"
    assert page.value_hint.text() == "Dota 2 is a Steam game. The rule now watches for the game."
    assert page.name.text() == "Dota 2" and page.value.isHidden() and page.choose_btn.isHidden()
    page._save()
    rule = engine.add.call_args.args[0]
    assert (rule.name, rule.trigger, rule.value, rule.also) == ("Dota 2", "game", "570", [])


def test_a_non_steam_games_shortcut_becomes_a_rule_for_that_game(app, monkeypatch, tmp_path):
    page, engine = picker(monkeypatch)
    shortcut = tmp_path / "Desktop/My Emulator.desktop"  # as Steam writes it for a game that isn't its own
    shortcut.parent.mkdir()
    shortcut.write_text("[Desktop Entry]\nType=Application\nName=My Emulator\n"
                        "Exec=steam steam://rungameid/11651590501294931968\n")
    browse(monkeypatch, page, shortcut)
    assert page.pages.currentIndex() == 1 and page.trigger.value() == "game"
    assert (page.game_box.currentData(), page.game_box.currentText()) == ("2712847316", "My Emulator")
    assert page.value_hint.text() == "My Emulator is a Steam game. The rule now watches for the game."
    page._save()
    rule = engine.add.call_args.args[0]
    running = context.parse_environ(b"SteamAppId=0\0SteamGameId=11651590501294931968\0")  # the game, started
    assert running == (2712847316, True)
    game = context.Game(appid=running[0], name="My Emulator", pid=1, art=None)
    assert (rule.trigger, rule.value) == ("game", "2712847316")
    assert rule.matches(context.Context(app="steam_app_default", title="", pid=None, game=game, media=()))


def test_browsing_for_a_windows_program_says_it_fits_wine_only(app, monkeypatch, tmp_path):
    page, engine = picker(monkeypatch)
    assert page.browse_btn.text() == "Browse for a file…"
    page.browse_btn.click()  # the dialog closed without a file
    assert page.pages.currentIndex() == 2 and page.picker_note.isHidden()
    exe = tmp_path / "Game Launcher.EXE"
    exe.write_bytes(b"MZ")
    browse(monkeypatch, page, exe)
    assert page.pages.currentIndex() == 1
    assert (page.name.text(), page.value.text(), page.editing.also) == ("Game Launcher.EXE", "game launcher.exe", [])
    assert page.value_hint.text() == ("Matches a Windows program started with Wine. A game started from Steam, Lutris "
                                      "or Heroic has another name: open it once and pick it from “Recently seen…”.")
    engine.seen_session = {"game launcher.exe"}  # it ran, under plain Wine: the note has done its job
    page._engine_changed()
    assert page.value_hint.text() == SEEN.format(name="Game Launcher.EXE")


def test_browsing_never_stores_a_guess_without_saying_so(app, monkeypatch, tmp_path):
    page, engine = picker(monkeypatch)
    browse(monkeypatch, page, program_file(tmp_path / "My-Tool"))  # a program no launcher starts
    assert page.pages.currentIndex() == 1 and (page.value.text(), page.editing.also) == ("my-tool", [])
    assert page.value_hint.text() == ("This is a guess from the file name. Open the program once and come back; if "
                                      "it still isn't seen, pick it from “Recently seen…”.")
    page._engine_changed()
    assert page.value_hint.text().startswith("This is a guess")  # until it is seen
    engine.context = window("my-tool")
    page._engine_changed()
    assert page.value_hint.text() == IN_FRONT.format(name="My-Tool")
    engine.context = None
    page.value.setText("my-tool2")  # typed over: no longer the guess
    assert page.value_hint.text() == NOT_SEEN.format(name="my-tool2")


def test_browsing_for_a_file_that_says_nothing_stores_nothing(app, monkeypatch, tmp_path):
    page, engine = picker(monkeypatch)
    browse(monkeypatch, page, program_file(tmp_path / "python3"))  # many programs run through it
    assert page.pages.currentIndex() == 2 and not page.picker_note.isHidden()
    assert page.picker_note.text() == ("Many programs run through python3, so it can't tell them apart. Open your "
                                       "program once, then pick it from “Recently in front”.")
    notes = tmp_path / "notes.txt"
    notes.write_text("not a program")
    browse(monkeypatch, page, notes)
    assert page.picker_note.text() == CANT_TELL
    browse(monkeypatch, page, tmp_path / "gone")
    assert page.picker_note.text() == CANT_TELL
    in_terminal = tmp_path / "top.desktop"
    in_terminal.write_text("[Desktop Entry]\nType=Application\nName=Top\nExec=top\nTerminal=true\n")
    browse(monkeypatch, page, in_terminal)  # its window is the terminal's
    assert page.picker_note.text() == CANT_TELL
    assert page.pages.currentIndex() == 2
    assert (page.value.text(), page.editing.also, page.name.text()) == ("", [], "New rule")
    page.back_btn.click()
    page.choose_btn.click()
    assert page.picker_note.isHidden()  # opened again: nothing left over
    page._save()
    engine.add.assert_not_called()


def test_browsing_for_a_launcher_is_like_choosing_its_program(app, monkeypatch, tmp_path):
    page, _ = picker(monkeypatch)
    launcher = tmp_path / "My App.desktop"
    launcher.write_text("[Desktop Entry]\nType=Application\nName=My App\nExec=/opt/my-app/bin/myapp %U\n"
                        "StartupWMClass=MyApp\n")
    browse(monkeypatch, page, launcher)
    assert page.pages.currentIndex() == 1
    assert (page.name.text(), page.value.text(), page.editing.also) == ("My App", "my app", ["myapp"])


def test_browsing_for_a_file_in_a_steam_library_makes_a_game_rule(app, monkeypatch, tmp_path):
    library = tmp_path / "SteamLibrary/steamapps"
    game = program_file(library / "common/dota 2 beta/game/dota.sh")
    (library / "appmanifest_570.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"570"\n\t"name"\t\t"Dota 2"\n\t"installdir"\t\t"dota 2 beta"\n}\n')
    page, engine = picker(monkeypatch, [KATE])
    browse(monkeypatch, page, game)
    assert page.pages.currentIndex() == 1 and page.trigger.value() == "game" and page.game_box.currentData() == "570"
    assert page.value_hint.text() == "Dota 2 is a Steam game. The rule now watches for the game."
    page.game_box.setCurrentIndex(0)  # "Any game" picked instead: the usual line again
    page.game_box.activated.emit(0)
    assert page.value_hint.text().startswith("Steam and Proton games are found automatically")
    page.game_box.setCurrentIndex(page.game_box.findData("570"))
    page._save()
    rule = engine.add.call_args.args[0]
    assert (rule.name, rule.trigger, rule.value) == ("Dota 2", "game", "570")


def test_a_file_several_programs_start_asks_which_one(app, monkeypatch, tmp_path):
    office = program_file(tmp_path / "opt/office/program/soffice")
    writer = apps.App("writer", "Writer", program="soffice", classes=("libreoffice-writer",), command=str(office))
    calc = apps.App("calc", "Calc", program="soffice", classes=("libreoffice-calc",), command=str(office))
    page, _ = picker(monkeypatch, [calc, KATE, writer])
    browse(monkeypatch, page, office)
    assert page.pages.currentIndex() == 2
    assert page.picker_note.text() == "Several programs start this file. Pick the one you mean."
    choose = page.candidates.itemAt(0).widget()
    assert shown(choose) == ["Calc", "Writer"]
    row(choose, "Writer").click()
    assert page.pages.currentIndex() == 1
    assert (page.name.text(), page.value.text(), page.editing.also) == ("Writer", "libreoffice-writer", [])
    page.choose_btn.click()
    assert page.candidates.count() == 0 and page.picker_note.isHidden()  # the question is gone with its answer


def test_a_program_is_chosen_by_clicking_its_window(app, monkeypatch, nothing_real):
    asked = nothing_real
    page, _ = picker(monkeypatch)
    assert asked == [] and not page.click_btn.isHidden()  # nothing is asked of KWin until the button is pressed
    assert page.click_btn.text() == "Click a window…"
    page.click_btn.click()
    assert len(asked) == 1 and not page.click_btn.isEnabled()
    assert page.picker_note.text() == "Click the program's window now. Esc cancels." and not page.picker_note.isHidden()
    asked[0]({"resourceClass": "Discord", "desktopFile": "", "caption": "#general", "pid": 4242}, None)
    assert page.pages.currentIndex() == 1  # KWin's name for the window, lower case: what a rule compares
    assert (page.name.text(), page.value.text(), page.editing.also) == ("Discord", "discord", ["com.discordapp.discord"])
    page.choose_btn.click()
    assert page.click_btn.isEnabled() and page.picker_note.isHidden()
    page.click_btn.click()
    asked[1]({"resourceClass": "Some-Game.x86_64", "pid": 77}, None)  # a window no launcher knows
    assert (page.name.text(), page.value.text(), page.editing.also) == ("some-game.x86_64", "some-game.x86_64", [])
    page.choose_btn.click()
    page.click_btn.click()
    asked[2]({"resourceClass": "steam_app_570"}, None)  # a game's window, clicked: that window, as asked
    assert (page.trigger.value(), page.name.text(), page.value.text(), page.editing.also) == (
        "app", "Dota 2", "steam_app_570", [])


def test_a_window_that_was_clicked_needs_no_more_proof(app, monkeypatch, nothing_real):
    asked = nothing_real
    page, engine = picker(monkeypatch, ctx=window("g502-hub"))  # G502 Hub just started: it saw nothing yet

    def click(window_class):
        page.choose_btn.click() if page.pages.currentIndex() == 1 else None
        page.click_btn.click()
        asked[-1]({"resourceClass": window_class, "caption": "Untitled", "pid": 4242}, None)
        return page.value_hint.text()

    # KWin's crosshair doesn't bring the window to the front, so the app never saw it there: the click is the proof
    assert click("org.kde.kate") == CLICKED.format(name="Kate")
    assert (page.value.text(), page.editing.also) == ("org.kde.kate", ["kate"])
    page._engine_changed()  # and stays it at the next look
    assert page.value_hint.text() == CLICKED.format(name="Kate")
    engine.seen_session = {"org.kde.kate"}  # seen in front since: that says more
    page._engine_changed()
    assert page.value_hint.text() == SEEN.format(name="Kate")
    engine.seen_session = set()
    page.value.setText("mpv")  # another name was never clicked
    assert page.value_hint.text() == NOT_SEEN.format(name="mpv")
    assert click("Some-Game.x86_64") == CLICKED.format(name="some-game.x86_64")  # a window no launcher knows
    assert click("python3") == SHARED.format(name="python3")  # clicked, but not this program's alone
    page.choose_btn.click()
    row(page.installed_list, "Discord").click()  # chosen from the list after all: nobody clicked its window
    assert page.value_hint.text() == NOT_SEEN.format(name="Discord")
    page.choose_btn.click()
    row(page.installed_list, "Kate").click()  # Kate's was: by either of its names
    assert page.value_hint.text() == CLICKED.format(name="Kate")
    assert "org.kde.kate" not in engine.seen_session and "org.kde.kate" not in engine.seen_apps  # the page's own note
    page.edit(Rule("Other", "app", "org.kde.kate"), new=True)  # for the rule that was open, not for the next
    assert page.value_hint.text() == NOT_SEEN.format(name="Kate")


def test_a_click_that_gives_no_program_stores_nothing(app, monkeypatch, nothing_real):
    import os
    asked = nothing_real
    page, engine = picker(monkeypatch)

    def click(info, error):
        page.click_btn.click()
        asked[-1](info, error)
        assert page.click_btn.isEnabled() and page.pages.currentIndex() == 2
        return page.picker_note.text() if not page.picker_note.isHidden() else None

    own = "That was G502 Hub's own window. Press “Click a window…” again, then click the program's window."
    nameless = "That window doesn't say which program it belongs to, so a rule can't look for it."
    failed = "KDE didn't say which window was clicked. Try again, or pick the program from the list."
    assert click(None, system.CANCELLED) is None  # Esc: as if nothing had been asked
    assert click({"resourceClass": "g502-hub", "pid": 1}, None) == own
    assert click({"resourceClass": "python3", "pid": os.getpid()}, None) == own  # whatever it calls itself
    assert click({"resourceClass": "", "caption": "glxgears"}, None) == nameless
    assert click({"caption": "glxgears"}, None) == nameless
    assert click({"resourceClass": 7}, None) == nameless
    assert click(None, "org.freedesktop.DBus.Error.NoReply: Did not receive a reply.") == failed
    assert click(None, "org.freedesktop.DBus.Error.ServiceUnknown: no org.kde.KWin") == failed
    assert click("not a window", None) == failed
    assert click(None, None) == failed
    monkeypatch.setattr(system, "pick_window", lambda done, **kw: done(None, "no session bus"))  # answered at once
    page.click_btn.click()
    assert page.picker_note.text() == failed and page.click_btn.isEnabled()
    assert (page.name.text(), page.value.text(), page.editing.also) == ("New rule", "", [])
    monkeypatch.setattr(system, "pick_window", lambda done, **kw: asked.append(done))
    page.click_btn.click()
    page.back_btn.click()  # an answer that comes after the picker was left is for nobody
    asked[-1]({"resourceClass": "kate"}, None)
    assert page.pages.currentIndex() == 1 and page.value.text() == ""
    page.choose_btn.click()
    page.click_btn.click()
    first = asked[-1]
    page.back_btn.click()
    page.choose_btn.click()  # nor one that was asked for the last time the picker was open
    first({"resourceClass": "kate"}, None)
    assert page.pages.currentIndex() == 2 and page.value.text() == "" and page.click_btn.isEnabled()
    page._close_editor()
    first({"resourceClass": "kate"}, None)  # nor with no rule being edited
    assert page.pages.currentIndex() == 0
    engine.add.assert_not_called()


def test_a_window_name_that_programs_share_is_said_to_be_shared(app, monkeypatch, nothing_real):
    asked = nothing_real
    tool = apps.App("org.example.tool", "Tool", classes=("org.example.tool", "java"), wmclass="java")
    page, engine = picker(monkeypatch, [KATE, tool], seen=["python3", "org.kde.kate"], ctx=window("python3"))
    page.click_btn.click()
    asked[-1]({"resourceClass": "python3", "pid": 4242}, None)  # a Python tool without a window name of its own
    assert page.pages.currentIndex() == 1 and (page.value.text(), page.editing.also) == ("python3", [])
    # in front right now, but so is every other program that runs through Python: not "The rule matches."
    assert page.value_hint.text() == SHARED.format(name="python3")
    engine.context = window("g502-hub")
    page._engine_changed()  # and it stays said, whatever is in front
    assert page.value_hint.text() == SHARED.format(name="python3")
    page.choose_btn.click()
    row(page.recent_list, "python3").click()  # from "Recently in front": the same
    assert page.value.text() == "python3" and page.value_hint.text() == SHARED.format(name="python3")
    for name in ("electron", "Java", "python3.14", "steam_app_default", "steam_proton"):
        page.value.setText(name)  # typed, seen or not
        assert page.value_hint.text() == SHARED.format(name=name.lower()), name
    page.choose_btn.click()
    row(page.installed_list, "Tool").click()  # its launcher says its window is called as every Java program's
    assert (page.value.text(), page.editing.also) == ("org.example.tool", ["java"])
    assert page.value_hint.text() == SHARED.format(name="java")
    page.value.setText("org.kde.kate")  # a name of its own: as before
    assert page.value_hint.text() == SEEN.format(name="Kate")
    page.value.setText("steam_app_570")
    assert page.value_hint.text() == NOT_SEEN.format(name="steam_app_570")
    page._save()  # a remark, not a refusal: the rule is theirs to make
    assert engine.add.call_args.args[0].value == "steam_app_570"


def test_clicking_a_window_is_offered_only_where_kwin_is(app, monkeypatch, nothing_real):
    page, engine = picker(monkeypatch)
    assert not page.click_btn.isHidden()
    engine.watcher.only_on_plasma = True  # another desktop: there is no KWin to ask
    page._engine_changed()
    assert page.click_btn.isHidden() and not page.browse_btn.isHidden()
    engine.watcher.only_on_plasma, engine.watcher.no_dbus_fast = False, True  # no rule for an app works either
    page._engine_changed()
    assert page.click_btn.isHidden()
    engine.watcher.no_dbus_fast, engine.watcher.errors = False, {"dbus": "ConnectionRefusedError: no bus"}
    page._engine_changed()
    assert page.click_btn.isHidden()
    engine.watcher.errors = {"kwin": "RuntimeError: KWin refused to load the active-window script"}
    page._engine_changed()
    assert not page.click_btn.isHidden()  # KWin is there, whatever else went wrong
    engine.watcher = None  # not watching at all
    page.back_btn.click()
    page.choose_btn.click()
    assert page.click_btn.isHidden()
    assert nothing_real == []  # and none of this asked KWin anything


def test_long_program_names_dont_widen_the_panel(app, monkeypatch):
    from g502hub.gui import theme
    from g502hub.gui.app import PANEL_WIDTH
    name, window_class = "Entwicklungsumgebung" * 4, "com.example.a-long-id." * 2 + "x" * 16
    assert (len(name), len(window_class)) == (80, 60)
    long = apps.App("long", name, "IDE", "", "", (window_class,))
    game = apps.App("game", name.upper(), classes=("steam_app_1",), steam_appid="1")
    page, engine = picker(monkeypatch, [game, long, KATE], seen=[window_class, "W" * 60])
    page.panel.setStyleSheet(theme.STYLESHEET)  # the fonts the window has
    room = PANEL_WIDTH - 64  # the panel less its margins
    picker_page, editor = page.pages.pages[2], page.pages.pages[1]
    assert picker_page.minimumSizeHint().width() <= room
    page._take(apps.Found(apps.NONE, name="x" * 90, reason=apps.RUNTIME))  # a long file name in the note
    assert "x" * 39 + "…" in page.picker_note.text() and "x" * 40 not in page.picker_note.text()
    assert picker_page.minimumSizeHint().width() <= room
    page._take(apps.Found(apps.CHOOSE, name="x", candidates=(long, game)))
    assert picker_page.minimumSizeHint().width() <= room
    row(page.installed_list, name).click()
    assert page.name.text() == name[:39] + "…" and page.value.text() == window_class
    assert page.value_hint.text() == SEEN.format(name=name[:39] + "…")
    assert editor.minimumSizeHint().width() <= room  # with a long name in "Recently seen…" too
    page.value.setText("y" * 70)  # a long name without a program: cut short in the sentence
    assert page.value_hint.text() == NOT_SEEN.format(name="y" * 39 + "…")
    assert editor.minimumSizeHint().width() <= room
    page.choose_btn.click()
    page._take(apps.pick(game))  # a game with a long name in the list of games
    assert page.game_box.currentText() == name.upper() and editor.minimumSizeHint().width() <= room
    assert page.panel.widget().minimumSizeHint().width() <= PANEL_WIDTH


def test_the_picker_is_laid_out_right_to_left_for_arabic(app, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    picture = QImage(48, 48, QImage.Format.Format_RGB32)
    picture.fill(QColor("#ff0000"))
    picture.save(str(tmp_path / "kate.png"))
    kate = apps.App("org.kde.kate", "Kate", "", str(tmp_path / "kate.png"), "kate", ("org.kde.kate", "kate"))

    def red(image, x, y):
        color = image.pixelColor(x, y)
        return color.red() > 200 and color.green() < 60 and color.blue() < 60

    for direction in (Qt.LayoutDirection.RightToLeft, Qt.LayoutDirection.LeftToRight):
        app.setLayoutDirection(direction)
        try:
            page, _ = picker(monkeypatch, [kate], seen=["org.kde.kate"])
            page.panel.resize(440, 600)
            assert not page.panel.grab().isNull()  # the whole page paints
            kate_row = row(page.installed_list, "Kate")
            assert kate_row.layoutDirection() == direction and not kate_row.icon().isNull()
            kate_row.resize(376, 38)
            image = kate_row.grab().toImage()
        finally:
            app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        near, far = (376 - 22, 22) if direction == Qt.LayoutDirection.RightToLeft else (22, 376 - 22)
        assert red(image, near, 19) and not red(image, far, 19)  # the icon before the name, on the side text starts at


def test_a_programs_icon_is_found_without_the_icon_theme(app, monkeypatch, tmp_path):
    from PySide6.QtGui import QColor, QImage
    from g502hub.gui.pages.games import icon_for
    picture = QImage(48, 48, QImage.Format.Format_RGB32)
    picture.fill(QColor("#22aa66"))
    picture.save(str(tmp_path / "kate.png"))
    (tmp_path / "text.png").write_text("not a picture")

    def icon(named):  # of a program whose name and window class no icon theme has
        return icon_for(apps.App("x-no-such-program-1234", "X", icon=named, classes=("x-no-such-class-1234",)))

    assert not icon(str(tmp_path / "kate.png")).isNull()  # the picture the launcher names by its path
    assert icon("x-no-such-icon-1234") is None and icon("") is None
    assert icon(str(tmp_path / "gone.png")) is None and icon(str(tmp_path / "text.png")) is None
    assert icon(str(tmp_path)) is None
    monkeypatch.setattr(games, "PIXMAPS", str(tmp_path))  # in /usr/share/pixmaps, by name
    assert not icon("kate").isNull() and not icon("kate.png").isNull() and icon("text") is None
    (tmp_path / "sub").mkdir()
    monkeypatch.setattr(games, "PIXMAPS", str(tmp_path / "sub"))
    assert icon("../kate") is None  # a name, not a way to another folder
    monkeypatch.setattr(games, "ICON_MAX_BYTES", 10)  # a launcher can name any file: not a huge one
    assert icon(str(tmp_path / "kate.png")) is None


def test_a_programs_big_picture_is_kept_small(app, tmp_path):
    """A launcher's own picture is often 1024 px a side: kept whole it's 4 MB for an icon 24 px wide."""
    from PySide6.QtGui import QColor, QImage, QImageReader
    from g502hub.gui.pages.games import ICON_KEPT, icon_for
    picture = QImage(1024, 512, QImage.Format.Format_RGB32)
    picture.fill(QColor("#22aa66"))
    picture.save(str(tmp_path / "big.png"))
    picture.scaled(48, 32).save(str(tmp_path / "small.png"))
    (tmp_path / "drawn.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="2000" height="2000">'
                                        '<rect width="2000" height="2000" fill="#22aa66"/></svg>')

    def kept(file):
        icon = icon_for(apps.App("x-no-such-program-1234", "X", icon=str(tmp_path / file)))
        (size,) = icon.availableSizes()
        shown = icon.pixmap(24, 24).toImage()
        assert shown.pixelColor(shown.width() // 2, shown.height() // 2) == QColor("#22aa66"), file
        return size.width(), size.height()

    assert kept("big.png") == (ICON_KEPT, ICON_KEPT // 2)  # its shape stays
    assert kept("small.png") == (48, 32)  # a small one is kept as it is
    if b"svg" in QImageReader.supportedImageFormats():  # Qt's SVG reader is its own package on some systems
        assert kept("drawn.svg") == (ICON_KEPT, ICON_KEPT)


def test_long_names_in_the_editors_lists_dont_widen_the_panel(app, monkeypatch):
    from g502hub.gui import theme
    from g502hub.gui.app import PANEL_WIDTH
    monkeypatch.setattr(context, "installed_games", lambda: [(1, "W" * 70)])
    page, _ = page_with([], seen=["W" * 60])  # a window class as long as they get, in "Recently seen…"
    page.panel.setStyleSheet(theme.STYLESHEET)
    for trigger, value in (("app", "kate"), ("game", "1")):
        page.edit(Rule("Edit", trigger, value), new=True)
        assert page.pages.pages[1].minimumSizeHint().width() <= PANEL_WIDTH - 64, trigger


# ------------------------------------------------------------ lists that are filled again and again

def left_over(layout, fill, times=5):
    """Fill a layout again and again. What's still there of what it held before each time: the layout's
    own item for each widget, and the widgets."""
    items, rows = [], []
    for _ in range(times):
        here = [layout.itemAt(i) for i in range(layout.count())]
        assert here
        items += here
        rows += [item.widget() for item in here]
        fill()
        assert all(shiboken6.isValid(row) for row in rows[-len(here):])  # not under a click it's still handling
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    return sum(map(shiboken6.isValid, items)), sum(map(shiboken6.isValid, rows))


def test_the_rules_shown_again_leave_nothing_of_the_old_ones(app):
    """The cards are made again whenever another window comes to the front, for as long as the app runs."""
    page, engine = page_with([Rule(f"Rule {n}", "app", f"app{n}", slot=1) for n in range(10)])
    assert left_over(page.rule_list, page._show_rules) == (0, 0)
    assert page.rule_list.count() == len(page.panel.findChildren(RuleCard)) == 10
    engine.rules = []
    page._show_rules()
    assert left_over(page.rule_list, page._show_rules) == (0, 0)  # the line that says there are none


def test_the_pickers_lists_shown_again_leave_nothing_of_the_old_ones(app, monkeypatch):
    page, engine = picker(monkeypatch, seen=["firefox"])
    page._open_picker()

    def another_window():
        engine.seen_apps = [f"app{len(engine.seen_apps)}", *engine.seen_apps]
        page._show_recent()
    assert left_over(page.recent_box, another_window) == (0, 0)
    assert page.recent_box.count() == 1 and page.recent_box.itemAt(0).widget() is page.recent_list
    page._say("Pick one", PROGRAMS)
    assert left_over(page.candidates, lambda: page._say("Pick one", PROGRAMS)) == (0, 0)
    page._say("")
    assert page.candidates.count() == 0


def test_the_other_pages_lists_leave_nothing_either(app, monkeypatch, tmp_path):
    from g502hub import lightsync_bridge
    from g502hub.gui.pages import computer_profiles
    from g502hub.gui.pages.about import AboutPage
    from g502hub.gui.pages.assignments import AssignmentsPage
    from g502hub.gui.pages.macros import MacrosPage
    from g502hub.gui.pages.settings import SettingsPage
    from g502hub.gui.updates import Release, Updates
    from g502hub.keylabels import KeyLabels
    from g502hub.macros import Macro
    from g502hub.onboard import Disabled, Key, Unassigned
    monkeypatch.setattr(lightsync_bridge, "steam_prefixes", lambda: [("570", "Dota 2", tmp_path)])
    state = MagicMock(positions=tuple(range(11)), firmware=[], active_key=1)
    state.profile.return_value = SimpleNamespace(buttons=[Key(0x01, 0x06)] * 11, gshift=[Unassigned()] * 11)
    engine = MagicMock(macros=[Macro("Copy", []), Macro("Paste", [])], toggle_on=lambda *a: None,
                       macro_on=lambda *a: None)
    list_of = MacrosPage(state, MagicMock(), KeyLabels(), engine)
    list_of.refresh()
    assert left_over(list_of.list_col, list_of.refresh) == (0, 0) and list_of.list_col.count() == 2
    buttons = AssignmentsPage(state, MagicMock(), KeyLabels(), engine)
    buttons.refresh()  # Ctrl+C: "Copy", and its keys under it
    keys = buttons.detail_keys.layout()
    assert left_over(keys, buttons.refresh) == (0, 0) and keys.count() == 1
    updates = Updates()
    updates.latest = Release("99.0.0", "https://example.invalid/release", ("Faster", "Quieter"))
    about = AboutPage(state, MagicMock(), MagicMock(), updates)
    about.refresh()
    facts = about.info.count()
    assert left_over(about.info, about.refresh) == (0, 0) and about.info.count() == facts > 2
    assert left_over(about.notes, about._show_updates) == (0, 0) and about.notes.count() == 2
    prefs = SettingsPage(state, MagicMock(), MagicMock())
    prefs._show_bridge()
    assert left_over(prefs.bridge_col, prefs._show_bridge) == (0, 0) and prefs.bridge_col.count() >= 1
    grid = computer_profiles.CardGrid()  # the cards stay, and move to other columns
    cards = [QLabel(str(n)) for n in range(6)]
    grid.resize(600, 400)
    grid.show_cards(cards)
    places = [grid.grid.itemAt(i) for i in range(6)]
    grid.resize(900, 400)
    grid._place()
    assert grid.columns == 3 and not any(map(shiboken6.isValid, places)) and all(map(shiboken6.isValid, cards))
    assert [grid.grid.itemAtPosition(n // 3, n % 3).widget() for n in range(6)] == cards


def test_emptying_a_layout_leaves_its_stretch(app):
    from PySide6.QtWidgets import QHBoxLayout, QWidget
    from g502hub.gui.widgets import clear_layout
    host = QWidget()
    row = QHBoxLayout(host)
    for n in range(3):
        row.addWidget(QLabel(str(n)))
        row.addStretch()
    clear_layout(row)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert row.count() == 3 and not host.findChildren(QLabel)
    clear_layout(row)  # with nothing in it


# ------------------------------------------------------------ out of sight

class State(QObject):
    """The profiles a rule can switch to: five on the mouse, and those kept on the computer (id -> name)."""
    computerChanged, activeChanged, status = Signal(), Signal(), Signal(str, str)
    connected, zones = True, [1, 2]

    def __init__(self):
        super().__init__()
        self.profiles, self.kept = [SimpleNamespace(label=f"Slot {n}") for n in range(5)], {}
        self.active_key = 1

    heading_key = property(lambda self: self.active_key)

    def profile(self, n):
        return self.profiles[n - 1]

    def computer_profiles(self):
        return [SimpleNamespace(id=key) for key in self.kept]

    def computer_profile(self, key):
        return self.kept.get(key)

    def name_of(self, key):
        return self.kept[key]

    def activate(self, key, remember=True):
        self.active_key = key
        self.activeChanged.emit()

    def sync_leds(self, older_than):
        pass


class Window(app_mod.MainWindow):
    """The app's window with only the rules page in it."""
    _show_osd = _fill_profile_box = _sync_light = lambda self: None

    def __init__(self, page):
        QMainWindow.__init__(self)
        self.state, self._shown_profile = page.state, page.state.active_key
        self.pages, self.side = [page], SimpleNamespace(currentIndex=lambda: 0)
        self.setCentralWidget(page.panel)
        page.state.activeChanged.connect(self._active_changed)

    def resizeEvent(self, e):  # the rail isn't here
        QMainWindow.resizeEvent(self, e)


def looks(page):
    """What the page shows, widget by widget: its words, its choices, what's chosen."""
    settle()
    return [(type(w).__name__, w.isEnabled(), w.text() if hasattr(w, "text") else None,
             w.isChecked() if isinstance(w, QAbstractButton) else None,
             [w.itemText(i) for i in range(w.count())] + [w.currentText()] if isinstance(w, QComboBox) else None)
            for w in page.panel.findChildren(QWidget) if w.isVisibleTo(page.panel)]


def settle():
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@pytest.fixture
def two(app, monkeypatch):
    """The page in the app's window, and a second one on the same engine that stays on screen: what the
    window's has to show. two.see() brings a window to the front, two.made counts what the window's page does."""
    monkeypatch.setattr(apps, "scan", lambda **kw: list(PROGRAMS))
    state = State()
    engine = RulesEngine(state, MagicMock(override=None))
    front = SimpleNamespace(now=window("plasmashell"))
    engine.watcher = SimpleNamespace(current=lambda: front.now, errors={}, only_on_plasma=False, no_dbus_fast=False)
    for rule in (Rule("Browser", "app", "firefox", lighting="color", color="#ff0000"),
                 Rule("Shooter", "app", "cs2", slot=3), Rule("Editor", "title", "main.py", slot=2)):
        engine.add(rule)
    mine, other = [GamesPage(state, MagicMock(), MagicMock(), engine) for _ in range(2)]
    made = {"_show_now": 0, "_show_rules": 0}
    for name in made:
        def count(name=name, real=getattr(mine, name)):
            made[name] += 1
            real()
        monkeypatch.setattr(mine, name, count)
    win = Window(mine)
    state.activeChanged.connect(other.reset)
    for w in (win, other.panel):
        w.resize(440, 700)
        w.show()
    for page in (mine, other):
        page.refresh()

    def see(app, title=""):
        front.now = context.Context(app=app, title=title, pid=None, game=None, media=())
        engine._tick()
    yield SimpleNamespace(window=win, mine=mine, other=other, engine=engine, state=state, see=see, made=made)
    for w in (win, other.panel):
        w.hide()
        w.deleteLater()


@pytest.mark.parametrize("part", ["list", "editor", "picker"])
def test_after_the_tray_the_page_shows_what_one_left_open_shows(two, part):
    mine, engine, state = two.mine, two.engine, two.state
    for page in (mine, two.other):
        if part != "list":
            page.edit(engine.rules[0])
        if part == "picker":
            page._open_picker()
    two.window.hide()
    before = looks(mine)
    assert before == looks(two.other)
    two.made.update(_show_now=0, _show_rules=0)
    for n in range(20):
        two.see("kate", f"{n} files")
    two.see("firefox", "News")  # the first rule comes on
    assert engine.active.name == "Browser"
    engine.update(Rule("Shooter 2", "app", "cs2", slot=4, id=engine.rules[1].id))
    engine.remove(engine.rules[2].id)
    engine.add(Rule("Paint", "app", "krita", slot=5))
    state.kept["c0000001"] = "Elden Ring"
    state.computerChanged.emit()
    assert two.made == {"_show_now": 0, "_show_rules": 0} and looks(mine) == before  # nobody saw any of it
    state.activate(2)
    two.see("discord", "Chat")
    two.made.update(_show_now=0, _show_rules=0)
    two.window.show()
    assert two.made == {"_show_now": 1, "_show_rules": int(part == "list")}  # once, for all of it
    assert looks(mine) == looks(two.other) != before and "c0000001" in mine.slot.values
    two.see("firefox", "Mail")  # and from now on it follows again
    assert looks(mine) == looks(two.other) and two.made["_show_now"] > 1


def test_with_nothing_new_the_page_isnt_made_again(two):
    two.window.hide()
    two.made.update(_show_now=0, _show_rules=0)
    two.window.show()
    assert two.made == {"_show_now": 0, "_show_rules": 0} and looks(two.mine) == looks(two.other)


def test_behind_another_page_it_waits_until_it_is_opened(two):
    two.mine.panel.hide()  # as the window does with the page that isn't the open one
    two.made.update(_show_now=0, _show_rules=0)
    two.see("firefox", "News")
    assert two.made == {"_show_now": 0, "_show_rules": 0}
    two.mine.panel.show()
    two.mine.activate()
    assert two.made == {"_show_now": 1, "_show_rules": 1} and looks(two.mine) == looks(two.other)
    two.window.hide()
    two.window.show()
    assert two.made["_show_rules"] == 1  # it was brought up to date already
