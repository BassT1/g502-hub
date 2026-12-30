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
