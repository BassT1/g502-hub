"""Widgets that keep long translations from widening the side panel."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from g502hub.gui.pages.assignments import AssignmentsPage  # noqa: E402
from g502hub.gui.widgets import CheckBox, ElideButton  # noqa: E402
from g502hub.keylabels import KeyLabels  # noqa: E402
from g502hub.onboard import Binding, Disabled, MouseButton, Unassigned  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_a_long_check_box_label_wraps_instead_of_widening(app):
    box = CheckBox("Beim Schließen des Fensters in der Systemleiste weiterlaufen lassen, damit alles weiterläuft")
    assert box.minimumSizeHint().width() < 150
    assert box.heightForWidth(180) > box.heightForWidth(2000)  # more lines when narrow
    box.show()
    box.resize(180, box.heightForWidth(180))
    app.processEvents()
    assert not box.isChecked()
    box.click()
    assert box.isChecked() and box.text().startswith("Beim")
    assert box.hitButton(QPoint(170, box.height() - 2))  # the text toggles it too
    box.setText("Kurz")
    assert box.text() == "Kurz"


def test_a_button_shortens_its_label_rather_than_its_panel(app):
    b = ElideButton("Restaurar predeterminado de fábrica")
    assert b.minimumSizeHint().width() == ElideButton.MIN_WIDTH
    full = b.sizeHint().width()
    b.show()  # a hidden widget only hears about its size once shown
    b.resize(100, 34)
    app.processEvents()
    shown = QPushButton.text(b)
    assert shown.endswith("…") and b.toolTip() == b.text() == "Restaurar predeterminado de fábrica"
    b.resize(full + 10, 34)
    app.processEvents()
    assert QPushButton.text(b) == b.text() and b.toolTip() == ""
    b.close()


def test_a_button_with_an_icon_shortens_its_label_to_the_room_beside_the_icon(app):
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QStyle, QStyleOptionButton
    from g502hub.gui import theme
    b = ElideButton("")
    b.setStyleSheet(theme.STYLESHEET)  # the padding and the font the window has
    b.setIcon(theme.icon("crosshair"))
    b.show()
    icon = b.iconSize().width() + 4  # the icon and the gap the style puts after it
    assert icon >= 16

    def room():
        opt = QStyleOptionButton()
        b.initStyleOption(opt)
        return b.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, opt, b).width()

    def shown(text, width=184):  # 184 px: one of two side by side in the panel
        b.setText(text)
        b.resize(width, 34)
        app.processEvents()
        return QPushButton.text(b)

    def fits():
        return b.fontMetrics().horizontalAdvance(QPushButton.text(b)) + icon <= room()

    assert shown("Click a window…") == "Click a window…" and fits() and b.toolTip() == ""
    long = "Nach einer Datei suchen und sie auswählen…"
    cut = shown(long)
    assert cut.endswith("…") and cut != long and fits() and b.toolTip() == long
    # A label that would fit without the icon, but not beside it: cut too, and whole in the tooltip
    close = next(text for text in ("Fenster anklicken" + "n" * n + "…" for n in range(60))
                 if room() - icon < b.fontMetrics().horizontalAdvance(text) <= room())
    cut = shown(close)
    assert cut.endswith("…") and cut != close and fits() and b.toolTip() == close
    assert shown(close, 184 + icon) == close and fits() and b.toolTip() == ""  # with the room for both: whole
    b.setIcon(QIcon())  # without an icon the label has it all
    assert shown(close) == close and b.toolTip() == ""
    b.close()


def test_f13_to_f24_can_be_put_on_a_button(app):
    """They're on no keyboard to press them on, so the Keys page lists them (#25)."""
    profile = SimpleNamespace(buttons=[MouseButton(1 << i) for i in range(5)] + [Disabled()] * 6,
                              gshift=[Unassigned()] * 11)
    state = MagicMock(active_slot=1, positions=tuple(range(11)), factory=[])
    state.profile.return_value = profile
    state.edit.side_effect = lambda change: change(profile)
    engine = MagicMock(macros=[], toggle_on=lambda *a: None, macro_on=lambda *a: None)
    page = AssignmentsPage(state, MagicMock(), KeyLabels(), engine)
    page.on_view_click(6)
    listed = {b.text(): b for lst in page.choice_lists for b in lst.group.buttons()}
    for n in range(13, 25):
        listed[f"F{n}"].click()
        assert profile.buttons[6].encode() == Binding.parse(f"key:f{n}").encode() == bytes([0x80, 2, 0, 0x68 + n - 13])
        page.refresh()
        assert page.current.text() == f"F{n}" and listed[f"F{n}"].isChecked()


ESC, CTRL, SHIFT, ALT, KEY_W, KEY_LEFT = 1, 29, 42, 56, 17, 105  # as Linux numbers the keys


@pytest.fixture
def record(app):
    """Click the key recorder, then press (a key) and let go of (minus the key): what it reports."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from g502hub.gui.widgets import KeyCapture
    capture, got = KeyCapture(), []
    capture.captured.connect(lambda mods, usage: got.append((mods, usage)))
    capture.show()

    def run(*codes):
        got.clear()
        capture.setChecked(False)
        capture.setChecked(True)
        for code in codes:
            kind = QEvent.Type.KeyPress if code > 0 else QEvent.Type.KeyRelease
            # It goes by the scan code (X11's: 8 more), whatever the layout says the key is
            app.sendEvent(capture, QKeyEvent(kind, Qt.Key.Key_unknown, Qt.KeyboardModifier.NoModifier, abs(code) + 8, 0, 0))
        return list(got), capture.isChecked()
    yield run
    capture.setChecked(False)
    capture.close()


@pytest.mark.parametrize("codes, combo", [((ALT, KEY_LEFT), (4, 80)), ((CTRL, KEY_W), (1, 26)),
                                          ((CTRL, SHIFT, KEY_W), (3, 26))])
def test_a_recorded_key_keeps_its_modifiers(record, codes, combo):
    assert record(*codes) == ([combo], False)
    assert record(KEY_W) == ([(0, 26)], False)  # and the next one doesn't get them


def test_a_modifier_let_go_before_the_key_isnt_recorded(record):
    assert record(CTRL, SHIFT, -SHIFT, KEY_W) == ([(1, 26)], False)


def test_recording_a_key_or_a_modifier_alone_and_giving_up(record):
    assert record(KEY_LEFT) == ([(0, 80)], False)
    assert record(SHIFT) == ([], True)  # there may be more to come
    assert record(SHIFT, -SHIFT) == ([(2, 0)], False)
    assert record(CTRL, SHIFT, -SHIFT, -CTRL) == ([(3, 0)], False)
    assert record(ESC) == ([], False)
    assert record(CTRL, ESC) == ([(1, 41)], False)  # with a modifier it's a key like any other


def test_a_long_status_ends_in_an_ellipsis_and_shows_whole_on_hover(app):
    from g502hub.gui.widgets import ElideLabel
    label = ElideLabel("Rule “YouTube”: Color #ff1e1e, and then some more")
    label.show()  # a hidden widget only hears about its size once shown
    label.resize(80, 20)
    app.processEvents()
    assert QLabel_text(label).endswith("…") and label.toolTip() == label.text()
    label.resize(2000, 20)
    app.processEvents()
    assert QLabel_text(label) == label.text() and label.toolTip() == ""
    label.clear()
    label.resize(90, 20)
    app.processEvents()
    assert label.text() == "" and QLabel_text(label) == ""
    label.close()


def QLabel_text(label):
    from PySide6.QtWidgets import QLabel
    return QLabel.text(label)


def test_a_row_shortens_its_name_and_its_far_text_and_shows_them_whole_on_hover(app):
    from g502hub.gui.widgets import ActionRow
    fits = ActionRow("Kate", "org.kde.kate")
    fits.resize(376, 38)
    assert not fits.grab().isNull() and fits.shown() == ("Kate", "org.kde.kate") and fits.toolTip() == ""
    long_class = ActionRow("Kate", "com.example." + "x" * 60)
    long_class.resize(376, 38)
    long_class.grab()
    name, far = long_class.shown()  # the far text gives way, cut in its middle: both its ends tell
    assert name == "Kate" and far.startswith("com.ex") and far.endswith("xxx") and "…" in far and len(far) < 60
    assert long_class.toolTip() == "Kate\ncom.example." + "x" * 60  # whole here
    long_name = ActionRow("Entwicklungsumgebung " * 4, "org.kde.kate")
    long_name.resize(376, 38)
    long_name.grab()
    name, far = long_name.shown()  # a long name gives way to a short far text
    assert name.startswith("Entwicklungsumgebung") and name.endswith("…") and far == "org.kde.kate"
    assert long_name.toolTip() == "Entwicklungsumgebung " * 4 + "\norg.kde.kate"
    both = ActionRow("Entwicklungsumgebung " * 4, "com.example." + "x" * 60)
    both.resize(376, 38)
    name, far = both.shown()  # both long: each keeps about half
    assert name.endswith("…") and len(name) > 12 and "…" in far and len(far) > 12
    no_room = ActionRow("<b>Kate</b>", "org.kde.kate")  # a name from a file shows as it's written
    no_room.resize(60, 38)
    no_room.grab()
    assert no_room.shown()[1] == "" and no_room.toolTip() == "<p>&lt;b&gt;Kate&lt;/b&gt;\norg.kde.kate</p>"
    no_room.resize(376, 38)
    no_room.grab()
    assert no_room.shown() == ("<b>Kate</b>", "org.kde.kate") and no_room.toolTip() == ""
    keys = ActionRow("Fenster schließen", "Alt+F4")  # as on the Buttons page: nothing is cut there
    keys.resize(376, 38)
    assert keys.shown() == ("Fenster schließen", "Alt+F4")


def test_a_row_with_an_icon_mirrors_for_right_to_left(app):
    from PySide6.QtGui import QColor, QIcon, QPixmap
    from g502hub.gui.widgets import ActionRow
    red = QPixmap(48, 48)
    red.fill(QColor("#ff0000"))
    row = ActionRow("Kate", "org.kde.kate", icon=QIcon(red), words="text editor")

    def is_red(x):
        color = row.grab().toImage().pixelColor(x, 19)
        return color.red() > 200 and color.green() < 60 and color.blue() < 60

    row.resize(376, 38)
    assert is_red(22) and not is_red(376 - 22)  # before the name
    row.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    assert is_red(376 - 22) and not is_red(22)
    row.setChecked(True)  # with its check at the other side
    assert is_red(376 - 22) and not is_red(22)
    plain_row = ActionRow("Kate", "org.kde.kate")  # without one, nothing is kept free for it
    plain_row.resize(376, 38)
    assert plain_row.icon().isNull() and not plain_row.grab().isNull()


def test_rows_are_found_by_their_search_words_too(app):
    from g502hub.gui.widgets import ActionList
    rows = ActionList([("a", "Kate"), ("b", "Dolphin"), ("c", "Konsole")],
                      hints={0: "org.kde.kate", 1: "org.kde.dolphin"},
                      words={0: "Advanced Text Editor", 1: "File Manager"})

    def left(text):
        assert rows.filter(text) == len([b for b in rows.group.buttons() if not b.isHidden()])
        return [b.text() for b in rows.group.buttons() if not b.isHidden()]

    assert left("") == ["Kate", "Dolphin", "Konsole"]
    assert left("ko") == ["Konsole"] and left("ORG.KDE") == ["Kate", "Dolphin"]  # the name, the far text
    assert left("file man") == ["Dolphin"] and left("  editor ") == ["Kate"]  # the words
    assert left("zzz") == []
    picked = []
    rows.changed.connect(picked.append)
    rows.group.button(1).click()
    assert picked == ["b"] and rows.value() == "b"


def wheel(widget, notches=1):
    """Turn the wheel over a widget, up for a positive number; was it taken?"""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    at = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(at, QPointF(widget.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, 120 * notches),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def test_a_slider_can_leave_the_wheel_to_its_page(app):
    from PySide6.QtTest import QTest
    from g502hub.gui.widgets import SliderRow
    moved, saved = [], []
    row = SliderRow("Wait", 0, 30, wheel=False)
    row.moved.connect(moved.append)
    row.committed.connect(saved.append)
    row.set_value(0)
    assert not wheel(row.slider, 1) and not wheel(row.slider, 3)  # not taken: the page behind it scrolls
    row.set_value(10)
    assert not wheel(row.slider, -1)
    assert row.slider.value() == 10 and row.value_label.text() == "10" and moved == saved == []
    row.show()
    row.activateWindow()
    row.slider.setFocus()  # as after a click on it: the wheel still isn't its
    app.processEvents()
    assert row.slider.hasFocus()
    assert not wheel(row.slider, 1) and row.slider.value() == 10 and saved == []
    QTest.keyClick(row.slider, Qt.Key.Key_Right)  # the keyboard still steps and saves
    assert row.slider.value() == 11 and saved == [11]
    row.close()
    usual = SliderRow("Brightness", 0, 100)  # any other slider takes it, as before
    usual.committed.connect(saved.append)
    usual.set_value(50)
    assert wheel(usual.slider, 1) and usual.slider.value() > 50 and saved == [11, usual.slider.value()]
