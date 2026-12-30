"""GAMES & APPS page: rules that change lighting or profile for a game, app, window or video."""

import copy
import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, Qt, QUrl
from PySide6.QtGui import (QColor, QGuiApplication, QIcon, QImage, QImageReader, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from ... import apps, context, rules
from ...rules import LIGHTING, TRIGGERS, Rule
from .. import i18n, labels, system, theme
from ..chrome import Menu
from ..rules_engine import GRACE_MAX_S
from ..widgets import (ActionList, ColorPicker, Dropdown, ElideButton, SliderRow, Switch, Switcher, clear_layout,
                       heading, muted)
from . import Page

PIXMAPS = "/usr/share/pixmaps"  # where a program without an icon in the theme puts its picture
ICON_MAX_BYTES = 8 << 20  # a launcher can name any file as its icon: not a huge one
ICON_KEPT = 64  # px a side of a program's own picture that's kept: a row shows it at 24


class Cover(QWidget):
    """The picture of what's in front: the playing track's or video's art, the game's cover from the
    Steam library, or the app's icon; the colored tile only when there's none."""

    SIZE = 44
    CACHE = 24  # pictures kept, so going back to a song doesn't fetch it again

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.image = None  # a QImage that fills the tile
        self.icon = None  # or a QIcon drawn on a dark tile
        self.source = None
        self._cache = {}
        self._net = None
        self._pending = None

    def show_art(self, source, fallback_icon=None):
        """source: a file:// or https:// URL, or a path. Until (or unless) it loads, the icon."""
        if source == self.source and (self.image is not None or self._pending == source):
            return
        self.source, self.image, self.icon = source, None, fallback_icon
        if source:
            if source in self._cache:
                self.image = self._cache[source]
            elif source.startswith(("https://", "http://")):
                self._fetch(source)
            else:
                path = QUrl(source).toLocalFile() if source.startswith("file://") else source
                self._keep(source, QImage(path))
        self.update()

    def show_icon(self, icon):
        self.source, self.image, self.icon = None, None, icon
        self.update()

    def _keep(self, source, image):
        if image.isNull():
            return
        image = image.scaled(self.SIZE * 3, self.SIZE * 3, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                             Qt.TransformationMode.SmoothTransformation)
        self._cache[source] = image
        while len(self._cache) > self.CACHE:
            self._cache.pop(next(iter(self._cache)))
        if source == self.source:
            self.image = image
            self.update()

    def _fetch(self, url):
        """The player's own picture host (Spotify's, say); once per track, only while this shows."""
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
        if self._net is None:
            self._net = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(8000)
        self._pending = url
        reply = self._net.get(request)

        def done():
            if self._pending == url:
                self._pending = None
            if reply.error() == reply.NetworkError.NoError:
                data = reply.read(8 * 1024 * 1024)
                self._keep(url, QImage.fromData(data))
            reply.deleteLater()
        reply.finished.connect(done)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(r, 9, 9)
        p.setClipPath(clip)
        if self.image is not None:
            img = self.image  # cropped to fill the square, from the middle
            side = min(img.width(), img.height())
            src = QRectF((img.width() - side) / 2, (img.height() - side) / 2, side, side)
            p.drawImage(r, img, src)
        elif self.icon is not None and not self.icon.isNull():
            p.fillRect(r, QColor(theme.RAISED))
            p.drawPixmap(8, 8, self.icon.pixmap(self.SIZE - 16, self.SIZE - 16))
        else:  # nothing to show: a quiet tile with a screen
            p.fillRect(r, QColor(theme.RAISED))
            p.drawPixmap(11, 11, theme.icon("monitor-play", color=theme.FAINT, active=theme.FAINT,
                                            size=self.SIZE - 22).pixmap(self.SIZE - 22, self.SIZE - 22))
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)


def app_icon(name):
    """The icon theme's picture for an app ("firefox", "org.kde.dolphin", "Spotify"), or None."""
    for candidate in (name, name.lower(), name.lower().rsplit(".", 1)[-1]):
        if candidate and QIcon.hasThemeIcon(candidate):
            return QIcon.fromTheme(candidate)
    return None


def _picture(path):
    """A picture file as an icon, kept small; None for one that's missing, huge or not a picture."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > ICON_MAX_BYTES:
            return None
    except (OSError, ValueError):  # gone meanwhile, or a name no file can have
        return None
    reader = QImageReader(path)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > ICON_KEPT:
        # a program's picture is often 1024 px a side: QIcon(path) would keep those 4 MB for a small icon
        reader.setScaledSize(size.scaled(ICON_KEPT, ICON_KEPT, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return None if image.isNull() else QIcon(QPixmap.fromImage(image))


def icon_for(app):
    """A program's icon (an apps.App): the picture its launcher names, else the icon theme's by that
    name, else one in /usr/share/pixmaps, else the theme's for one of its window classes; or None."""
    name = app.icon
    if os.path.isabs(name):
        icon = _picture(name)
        if icon is not None:
            return icon
    elif name and QIcon.hasThemeIcon(name):
        return QIcon.fromTheme(name)
    elif name and "/" not in name:
        for file in (name, f"{name}.png", f"{name}.svg", f"{name}.xpm"):
            icon = _picture(os.path.join(PIXMAPS, file))
            if icon is not None:
                return icon
    for window_class in app.classes:
        icon = app_icon(window_class)
        if icon is not None:
            return icon
    return None


def own_classes():
    """What G502 Hub's own windows are called: the name of its launcher, which main() gives them."""
    return {name for name in (QGuiApplication.desktopFileName().lower(), "g502-hub") if name}


def short(name, most=40):
    """A name for a sentence or the rule's name: a long one (a window class has no spaces to wrap
    at) ends in "…" rather than widen the panel."""
    return name if len(name) <= most else name[:most - 1] + "…"


class RuleCard(QFrame):
    """A rule: its name, what it watches for, what it does, a switch; ⋯ for the rest.
    Clicking it opens it in the editor; the one in effect is tinted with its color."""

    def __init__(self, page, rule, active, game_names):
        super().__init__()
        self.setObjectName("RuleCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.page, self.rule = page, rule
        color = QColor(rule.color if rule.lighting in ("color", "breathing") else theme.ACCENT)
        if active:
            self.setStyleSheet(f"#RuleCard {{ background: rgba({color.red()}, {color.green()}, {color.blue()}, 22);"
                               f" border: 1px solid rgba({color.red()}, {color.green()}, {color.blue()}, 170); }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 10, 12)
        row.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        title = QHBoxLayout()
        title.setSpacing(8)
        name = QLabel(rule.name)
        name.setObjectName("CardTitle" if rule.enabled else "Muted")
        name.setStyleSheet("font-size: 14px; font-weight: 600;")
        title.addWidget(name)
        if active:
            badge = QLabel(self.tr("ACTIVE"))
            badge.setStyleSheet(f"color: {color.lighter(130).name()}; font-size: 10px; font-weight: 700; letter-spacing: 1.3px;")
            title.addWidget(badge)
        title.addStretch()
        texts.addLayout(title)
        trigger = muted(labels.rule_trigger(rule, game_names))
        texts.addWidget(trigger)
        action = QHBoxLayout()
        action.setSpacing(6)
        if rule.lighting in ("color", "breathing"):
            dot = QLabel()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(f"background: {rule.color}; border-radius: 4px;")
            action.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
        action.addWidget(muted(labels.rule_action(rule, page.profile_name), "Faint"), 1)
        texts.addLayout(action)
        row.addLayout(texts, 1)
        on = Switch()
        on.setToolTip(self.tr("Turn this rule on or off"))
        on.setChecked(rule.enabled)
        on.toggled.connect(lambda v: page.engine.update(replace(rule, enabled=v)))
        row.addWidget(on)
        more = QToolButton()
        more.setObjectName("More")
        more.setText("···")
        more.setFixedSize(28, 28)
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.clicked.connect(lambda: self._menu(more))
        row.addWidget(more)

    def _menu(self, anchor):
        page, rule = self.page, self.rule
        menu = Menu(self)
        menu.row(self.tr("Edit"), lambda: page.edit(rule), icon="macros")
        menu.row(self.tr("Check this rule earlier"), lambda: page.engine.move(rule.id, -1), icon="chevron-up")
        menu.row(self.tr("Check this rule later"), lambda: page.engine.move(rule.id, 1), icon="chevron-down")
        menu.addSeparator()
        menu.row(self.tr("Delete"), lambda: page.delete(rule), icon="trash", danger=True)
        menu.adjustSize()
        menu.popup(anchor.mapToGlobal(QPoint(anchor.width() - menu.sizeHint().width(), anchor.height() + 4)))
        self._open_menu = menu

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.page.edit(self.rule)


class GamesPage(Page):
    icon = "games"

    @property
    def title(self):
        return self.tr("GAMES & APPS")

    def __init__(self, state, view, keylabels, engine):
        super().__init__(state, view, keylabels)
        self.engine = engine
        self.toast = None  # set by the window: a note with Undo
        self.editing = None
        self.editing_new = False
        # The value the rule's other names (Rule.also) belong to, lower case; None once the field
        # was typed in: they came with a chosen program, and the rule then looks for what was typed
        self._also_for = None
        self._origin = (None, None, None)  # what the picker put in the rule: (apps kind, value, name)
        # The window classes KWin named for a click while this rule is open, lower case. KWin's
        # crosshair takes the click, so the window doesn't come to the front and the engine never sees it
        self._clicked = set()
        self._default_names = set()  # names the rule has that the user didn't choose
        self._problem = False  # the line under the value says why the rule can't be saved yet
        self._apps = None  # every installed program (apps.scan), read when the picker opens
        self._listed = []  # those the picker lists
        self._recent = None  # the window classes "Recently in front" shows
        self._asking = 0  # counts the questions "Click a window…" asked: only the last one's answer counts
        self._behind = False  # something the page shows changed while nobody could see it
        self._browse_dir = str(Path.home())
        self.pages = Switcher()
        self.pages.addWidget(self._list_page())
        self.pages.addWidget(self._editor_page())
        self.pages.addWidget(self._picker_page())
        self.layout.addWidget(self.pages)
        self.layout.addStretch()
        self._show_intro()
        engine.changed.connect(self._engine_changed)
        state.computerChanged.connect(self._computer_changed)

    # ------------------------------------------------------------ list

    def _list_page(self):
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(20)
        head = QHBoxLayout()
        title = QLabel(self.tr("Games & apps"))
        title.setObjectName("Title")
        title.setWordWrap(True)  # a long title wraps rather than widen the column
        head.addWidget(title, 1)
        self.add_btn = QPushButton(self.tr("+  New rule"))
        self.add_btn.setObjectName("Primary")
        self.add_menu = QMenu(self.add_btn)
        self.add_menu.aboutToShow.connect(self._fill_add_menu)
        self.add_btn.setMenu(self.add_menu)
        head.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(head)
        self.intro = QLabel()
        self.intro.setObjectName("Lead")
        self.intro.setWordWrap(True)
        col.addWidget(self.intro)
        col.addSpacing(-6)
        now = QFrame()
        now.setObjectName("NowCard")
        ncol = QVBoxLayout(now)
        ncol.setContentsMargins(16, 14, 16, 14)
        ncol.setSpacing(10)
        nhead = QHBoxLayout()
        nhead.setSpacing(8)
        live = QLabel()
        live.setFixedSize(7, 7)
        live.setStyleSheet(f"background: {theme.OK}; border-radius: 3px;")
        nhead.addWidget(live)
        nhead.addWidget(heading(self.tr("Right now")))
        nhead.addStretch()
        ncol.addLayout(nhead)
        playing = QHBoxLayout()
        playing.setSpacing(12)
        self.cover = Cover()
        playing.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignTop)
        ptexts = QVBoxLayout()
        ptexts.setSpacing(2)
        self.now_title = QLabel()
        self.now_title.setObjectName("CardTitle")
        self.now_title.setStyleSheet("font-size: 14px;")
        self.now_title.setTextFormat(Qt.TextFormat.PlainText)
        self.now_title.setMinimumWidth(60)
        ptexts.addWidget(self.now_title)
        self.now = muted("")
        self.now.setTextFormat(Qt.TextFormat.PlainText)
        ptexts.addWidget(self.now)
        playing.addLayout(ptexts, 1)
        ncol.addLayout(playing)
        col.addWidget(now)
        rules_box = QVBoxLayout()
        rules_box.setSpacing(8)
        rules_box.addWidget(heading(self.tr("Rules")))
        self.rule_list = QVBoxLayout()
        self.rule_list.setSpacing(8)
        rules_box.addLayout(self.rule_list)
        col.addLayout(rules_box)
        col.addLayout(self._wait_box())
        return w

    def _wait_box(self):
        """How long a rule stays on after its game, app or window has gone: the engine's wait, in tenths
        of a second. Dragging sets it at once and saves it on release. The wheel doesn't touch it: the
        slider is at the end of a page that scrolls, and a wait set to none must stay so."""
        box = QVBoxLayout()
        box.setSpacing(8)
        self.grace = SliderRow(self.tr("Wait before switching back"), 0, round(GRACE_MAX_S * 10),
                               lambda tenths: labels.duration(tenths * 100), wheel=False)
        self.grace.set_value(round(self.engine.grace_s * 10))
        self.grace.moved.connect(lambda tenths: self.engine.set_grace(tenths / 10, save=False))
        self.grace.committed.connect(lambda tenths: self.engine.set_grace(tenths / 10))
        self.grace.setToolTip(self.tr("A short wait keeps a window that only shows for a moment from switching your "
                                      "profile away and back. G502 Hub looks at what's in front about three times "
                                      "a second, so switching back can take up to 0.3 s longer."))
        box.addWidget(self.grace)
        self.grace_hint = muted(self.tr("How long a rule stays on once its game has ended or its window is no "
                                        "longer in front. A rule comes on without waiting. Media rules always "
                                        "wait 3 seconds."), "Faint")
        box.addWidget(self.grace_hint)
        return box

    def _game_names(self):
        names = {str(appid): name for appid, name in context.installed_games()}
        ctx = self.engine.context
        if ctx and ctx.game:
            names[str(ctx.game.appid)] = ctx.game.name
        return names

    def _fill_add_menu(self):
        m = self.add_menu
        m.clear()
        m.addAction(self.tr("For a program…"), self._new_for_program)
        ctx = self.engine.context
        now = []
        if ctx and ctx.game:
            now.append((self.tr("While {game} is running").format(game=ctx.game.name),
                        Rule(ctx.game.name, "game", str(ctx.game.appid), lighting="art")))
        for title in self.engine.seen_media[:5]:
            short = title if len(title) <= 40 else title[:39] + "…"
            now.append((self.tr("While “{short}” plays").format(short=short),
                        Rule(short, "media", title, lighting="color")))
        for app in self.engine.seen_apps[:5]:
            now.append((self.tr("While {app} is in front").format(app=app),
                        Rule(app, "app", app, lighting="color")))
        if now:
            sub = m.addMenu(self.tr("For something you did recently"))
            for text, rule in now:
                sub.addAction(text, lambda r=rule: self.edit(r, new=True))
        m.addSection(self.tr("Ready-made"))
        for template in rules.TEMPLATES:
            m.addAction(f"{labels.template_name(template)}  ·  {labels.rule_action(template)}",
                        lambda t=template: self.edit(replace(t, id=rules.new_id(), name=labels.template_name(t)),
                                                     new=True))
        m.addSeparator()
        m.addAction(self.tr("Blank rule"), lambda: self.edit(Rule(self.tr("New rule"), "media", ""), new=True))

    def _show_rules(self):
        clear_layout(self.rule_list)
        names = self._game_names()
        active = self.engine.active.id if self.engine.active else None
        for rule in self.engine.rules:
            self.rule_list.addWidget(RuleCard(self, rule, rule.id == active, names))
        if not self.engine.rules:
            self.rule_list.addWidget(muted(self.tr("No rules yet. Try YouTube from the ready-made ones."), "Faint"))

    def _show_now(self):
        e = self.engine
        if e.error or e.watcher is None:
            self.now_title.setText(e.error or self.tr("Not watching yet."))
            self.now.setText("")
            self.cover.hide()
            return
        ctx = e.context
        lines = []
        title = ""
        if ctx is None:
            title = self.tr("Looking…")
        else:
            playing = [m for m in ctx.media if m.status == "Playing"][:2]
            if playing:
                m = playing[0]
                title = m.title or self.tr("(untitled)")
                lines.append(self.tr("Playing in {player}").format(player=m.identity or m.player))
                self.cover.show_art(m.art or (ctx.game.art if ctx.game else None),
                                    app_icon(m.identity) or app_icon(m.player.rsplit(".", 1)[-1]))
            elif ctx.game:
                title = ctx.game.name
                lines.append(self.tr("Game: {name}").format(name=ctx.game.name))
                self.cover.show_art(ctx.game.art, app_icon("steam"))
            elif ctx.app:
                win = ctx.title if len(ctx.title) <= 60 else ctx.title[:59] + "…"
                title = win or ctx.app
                lines.append(self.tr("In front: {app}{sub}").format(app=ctx.app, sub=""))
                self.cover.show_icon(app_icon(ctx.app))
            if playing and ctx.game:
                lines.append(self.tr("Game: {name}").format(name=ctx.game.name))
            for m in playing[1:]:
                lines.append(self.tr("Playing: {title} · {player}").format(title=m.title or self.tr("(untitled)"),
                                                                           player=m.identity or m.player))
        if e.active and lines:
            lines[0] = f"{lines[0]} · {e.active.name}"  # "Playing in Firefox · YouTube", as designed
        else:
            lines.append(self.tr("Rule: {name}").format(name=e.active.name) if e.active else self.tr("No rule matches"))
        for source, problem in dict(e.watcher.errors).items():
            why = self._why_not({"kwin": "app", "dbus": "media"}.get(source))
            lines.append(why or f"({source}: {problem})")
        self.now_title.setText(title if len(title) <= 70 else title[:69] + "…")
        self.cover.setVisible(ctx is not None and bool(ctx.media or ctx.game or ctx.app))
        self.now.setText("\n".join(lines))

    def _why_not(self, trigger):
        """Why rules of this kind can't work here, if we know."""
        watcher = self.engine.watcher
        if watcher is None:
            return None
        if watcher.no_dbus_fast and trigger in ("app", "title", "media"):
            return self.tr("Rules for apps, window titles and media need dbus-fast, which isn't installed. Install the "
                           "package python-dbus-fast (python3-dbus-fast on Fedora, Debian and Ubuntu), then quit "
                           "G502 Hub from the tray menu and open it again.").replace("-", "\u2011")  # names in one piece
        if watcher.only_on_plasma and trigger in ("app", "title"):
            return self.tr("Rules for apps and window titles only work on KDE Plasma for now. On this desktop, "
                           "G502 Hub can't see which window is in front.")
        return None

    def _engine_changed(self):
        if self._in_sight():
            self._show_engine()

    def _computer_changed(self):
        if self._in_sight():
            self.refresh()

    def _in_sight(self):
        """Is the page on screen? The engine says something changed with every window that comes to the front and
        every new title, for days while the window is in the tray: until the page shows again it is only
        noted that there is something new."""
        seen = self.panel.isVisible()
        self._behind = self._behind or not seen
        return seen

    def catch_up(self):
        """The window shows again, with this page open. (Opening the page brings it up to date anyway.)"""
        if self._behind and self.panel.isVisible():
            self.refresh()

    def _show_engine(self):
        self._show_now()
        shown = self.pages.currentIndex()
        if shown == 0:
            self._show_rules()
        elif shown == 1:
            self._show_check()
        else:  # a program opened meanwhile is among the recent ones now
            self._show_recent()
            self.click_btn.setVisible(self._can_click())

    # ------------------------------------------------------------ editor

    def _editor_page(self):
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)
        self.editor_title = QLabel(self.tr("Rule"))
        self.editor_title.setObjectName("Title")
        col.addWidget(self.editor_title)
        col.addSpacing(4)
        col.addWidget(heading(self.tr("Name")))
        self.name = QLineEdit()
        self.name.setMaxLength(40)
        col.addWidget(self.name)

        col.addWidget(heading(self.tr("When")))
        triggers = [(k, self.tr(v)) for k, v in TRIGGERS.items()]
        self.trigger = Dropdown(triggers)
        self.trigger.changed.connect(lambda _: self._show_value_inputs())
        col.addWidget(self.trigger)
        self.game_box = QComboBox()
        self.game_box.activated.connect(lambda _: self._show_value_inputs())  # its line is about the game chosen
        col.addWidget(self.game_box)
        self.recent = QComboBox()
        for box in (self.game_box, self.recent):  # a long game or window name mustn't widen the panel
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(10)
        value_row = QHBoxLayout()
        value_row.setSpacing(8)
        self.value = QLineEdit()
        self.value.textEdited.connect(self._value_typed)  # by hand only, not what a choice put there
        self.value.textChanged.connect(self._value_changed)
        value_row.addWidget(self.value, 1)
        self.choose_btn = ElideButton(self.tr("Choose…"))  # for an app: from the installed programs
        self.choose_btn.clicked.connect(self._open_picker)
        value_row.addWidget(self.choose_btn)
        col.addLayout(value_row)
        self.recent.activated.connect(lambda i: self.value.setText(self.recent.itemData(i) or self.value.text()))
        col.addWidget(self.recent)
        self.value_hint = muted("", "Faint")
        col.addWidget(self.value_hint)
        self.also_hint = muted("", "Faint")  # the other window names an app rule looks for, while it has any
        self.also_hint.setTextFormat(Qt.TextFormat.PlainText)  # they come from files
        self.also_hint.hide()
        col.addWidget(self.also_hint)

        self.lighting_box = QWidget()  # hidden for a mouse without lights
        lcol = QVBoxLayout(self.lighting_box)
        lcol.setContentsMargins(0, 0, 0, 0)
        lcol.setSpacing(col.spacing())
        lcol.addWidget(heading(self.tr("Lighting")))
        lighting = [(None, self.tr("Don't change"))] + [(k, self.tr(v)) for k, v in LIGHTING.items()]
        self.lighting = Dropdown(lighting)
        self.lighting.changed.connect(lambda _: self._show_lighting_inputs())
        lcol.addWidget(self.lighting)
        self.color = ColorPicker()
        lcol.addWidget(self.color)
        self.period = SliderRow(self.tr("Breathing speed"), 1000, 12000, "{:,} ms", step=100)
        lcol.addWidget(self.period)
        self.lighting_hint = muted("", "Faint")
        lcol.addWidget(self.lighting_hint)
        col.addWidget(self.lighting_box)

        col.addWidget(heading(self.tr("Profile")))
        col.addWidget(muted(self.tr("Switch to another profile (its DPI levels, buttons and report rate) "
                                    "while the rule matches."), "Faint"))
        self.slot = Dropdown([])  # a slot, or the id of a profile on the computer
        # a long profile name mustn't widen the panel
        self.slot.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.slot.setMinimumContentsLength(10)
        self.slot_names()
        col.addWidget(self.slot)

        col.addSpacing(6)
        row = QHBoxLayout()
        self.delete_btn = QPushButton(self.tr("Delete"))
        self.delete_btn.setObjectName("Quiet")
        self.delete_btn.setIcon(theme.icon("trash"))
        self.delete_btn.clicked.connect(self._delete)
        row.addWidget(self.delete_btn)
        row.addStretch()
        cancel = QPushButton(self.tr("Cancel"))
        cancel.setObjectName("Quiet")
        cancel.clicked.connect(self._close_editor)
        row.addWidget(cancel)
        save = QPushButton(self.tr("Save rule"))
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        row.addWidget(save)
        col.addLayout(row)
        return w

    def edit(self, rule, new=False):
        self.editing, self.editing_new = copy.deepcopy(rule), new
        r = self.editing
        self._asking += 1  # a window clicked for the rule that was open before isn't for this one
        self._also_for = r.value.strip().lower() if r.trigger == "app" else None
        self._origin, self._problem, self._clicked = (None, None, None), False, set()
        # A name that is only the app's window class, or "New rule", gives way to a chosen program's
        self._default_names = {"", self.tr("New rule"), self.tr("Rule")}
        if r.trigger == "app":
            self._default_names.add(r.value)
        self.editor_title.setText(self.tr("New rule") if new else self.tr("Edit rule"))
        self.name.setText(r.name)
        self.trigger.set_value(r.trigger)
        self.game_box.clear()
        self.game_box.addItem(self.tr("Any game"), rules.ANY_GAME)
        for appid, name in context.installed_games():
            self.game_box.addItem(name, str(appid))
        if r.trigger == "game" and self.game_box.findData(r.value) < 0:
            self.game_box.addItem(self._game_names().get(r.value, f"Steam app {r.value}"), r.value)
        self.game_box.setCurrentIndex(max(self.game_box.findData(r.value), 0))
        self.value.setText("" if r.trigger == "game" else r.value)
        self.lighting.set_value(r.lighting if self._has_lights() else None)
        self.lighting_box.setVisible(self._has_lights())
        self.color.set_color(QColor(r.color))
        self.period.set_value(r.period_ms)
        self.slot_names(missing=r.profile)
        self.slot.set_value(r.profile or r.slot)
        self.delete_btn.setVisible(not new)
        self._show_value_inputs()
        self._show_lighting_inputs()
        self.pages.setCurrentIndex(1)
        self.panel.verticalScrollBar().setValue(0)

    def _show_value_inputs(self):
        trigger = self.trigger.value()
        self._problem = False
        self.game_box.setVisible(trigger == "game")
        self.value.setVisible(trigger != "game")
        self.choose_btn.setVisible(trigger == "app")
        self.recent.clear()
        if trigger == "app":
            self.value.setPlaceholderText(self.tr("Window class, e.g. firefox, mpv, org.kde.dolphin"))
            seen = self.engine.seen_apps
            self.value_hint.setText(self._check_text())
        elif trigger == "title":
            self.value.setPlaceholderText(self.tr("Text in the window title, e.g. YouTube"))
            seen = []
            self.value_hint.setText(self.tr("Matches any window title containing this text, upper or lower case."))
        elif trigger == "media":
            self.value.setPlaceholderText(self.tr("Text in the title, artist or page, e.g. youtube or One Piece"))
            seen = self.engine.seen_media
            self.value_hint.setText(self.tr("Matches while something is playing (browsers, mpv, VLC, Spotify, "
                                            "anime apps…) and its title, artist or web address contains this text."))
        else:
            seen = []
            kind, appid, name = self._origin
            if kind == apps.GAME and self.game_box.currentData() == appid:  # chosen as a program just now
                self.value_hint.setText(self.tr("{name} is a Steam game. The rule now watches for the "
                                                "game.").format(name=short(name)))
            else:
                self.value_hint.setText(self.tr("Steam and Proton games are found automatically, "
                                                "including non-Steam games added to Steam."))
        why = self._why_not(trigger)
        if why:
            self.value_hint.setText(why)
        if seen:
            self.recent.addItem(self.tr("Recently seen…"), None)
            for v in seen:
                self.recent.addItem(v if len(v) <= 50 else v[:49] + "…", v)
        self.recent.setVisible(bool(seen))
        self._show_also()

    def _value_typed(self, _text=""):
        """Typed in by hand: the rule looks for what the field says and nothing else. A program's
        other names came with a choice (the picker, or a saved rule), and go at the first key."""
        self._also_for = None
        self._value_changed()

    def _value_changed(self, _text=""):
        self._problem = False
        self._show_check()
        self._show_also()

    def _names(self):
        """The window classes the rule in the editor would match, lower case: what the field holds,
        and the program's other names while the field still holds what they came with."""
        value = self.value.text().strip().lower()
        if not value or self.editing is None:
            return []
        return [value] + ([n.lower() for n in self.editing.also] if value == self._also_for else [])

    def _show_also(self):
        """Under the line: the other window names the rule looks for, so that none is hidden."""
        others = self._names()[1:] if self.trigger.value() == "app" else []
        self.also_hint.setVisible(bool(others))
        if others:
            self.also_hint.setText(self.tr("Also matches windows called {names}.").format(
                names=", ".join(short(n) for n in others)))
            self.also_hint.setToolTip(", ".join(others) if any(n != short(n) for n in others) else "")

    def _check_text(self):
        """For an app: is a window by the rule's names in front, was one since the app started, or
        was one clicked for this rule? Before that, whether the name is one program's at all."""
        names = self._names()
        if not names:
            return self.tr("Choose a program, or type its window class.")
        kind, picked, name = self._origin
        if picked != names[0] or kind == apps.GAME:  # typed, or changed since: its program's name, if known
            known = apps.for_class(self._listed, names[0])
            kind, name = None, known.name if known else self.value.text().strip()
        name = short(name)
        shared = next((n for n in names if apps.is_shared(n)), None)
        if shared:  # python3, electron, steam_app_default: seen or not, it isn't this program's alone
            return self.tr("Other programs' windows are called {name} too. The rule is on for all of "
                           "them.").format(name=short(shared))
        e = self.engine
        if e.context is not None and e.context.app.lower() in names:
            return self.tr("{name} is in front right now. The rule matches.").format(name=name)
        if any(n in e.seen_session for n in names) or any(app.lower() in names for app in e.seen_apps):
            return self.tr("{name} has been in front since G502 Hub started. The rule matches.").format(name=name)
        if any(n in self._clicked for n in names):
            return self.tr("You clicked a window of {name}. The rule matches.").format(name=name)
        if kind == apps.GUESS:
            return self.tr("This is a guess from the file name. Open the program once and come back; if it "
                           "still isn't seen, pick it from “Recently seen…”.")
        if kind == apps.WINDOWS or names[0].endswith(".exe"):
            return self.tr("Matches a Windows program started with Wine. A game started from Steam, Lutris "
                           "or Heroic has another name: open it once and pick it from “Recently seen…”.")
        return self.tr("Not seen yet. Open {name} once and come back: this line then tells you whether the "
                       "rule matches.").format(name=name)

    def _show_check(self):
        """The line under an app's name, again: another window is in front, or the name changed."""
        if self.editing is None or self._problem or self.trigger.value() != "app":
            return
        self.value_hint.setText(self._why_not("app") or self._check_text())

    def _show_lighting_inputs(self):
        kind = self.lighting.value()
        self.color.setVisible(kind in ("color", "breathing"))
        self.period.setVisible(kind == "breathing")
        hints = {
            "art": self.tr("Takes two colors from the picture of what's playing: the album in Spotify, the "
                           "video's thumbnail, or the game's cover in your Steam library. They change with "
                           "each song."),
            "game": self.tr("Lets the game drive the lights: live events in CS2 and Dota 2, and Proton games "
                            "with Logitech lighting once the LIGHTSYNC bridge is on (Settings). Other games "
                            "get their cover art colors."),
            "screen": self.tr("Uses your Screen sampler settings from Lightsync."),
            "audio": self.tr("Uses your Audio visualizer settings from Lightsync."),
            "wave": self.tr("Uses your Color wave settings from Lightsync."),
            "dpi": self.tr("Uses your DPI colors from Lightsync."),
        }
        self.lighting_hint.setText(hints.get(kind, ""))
        self.lighting_hint.setVisible(kind in hints)

    def _save(self):
        r = self.editing
        r.name = self.name.text().strip() or self.tr("Rule")
        r.trigger = self.trigger.value() or "media"
        r.value = self.game_box.currentData() if r.trigger == "game" else self.value.text().strip()
        r.lighting = self.lighting.value() if self._has_lights() else None
        r.color = self.color.color().name()
        r.period_ms = self.period.slider.value()
        target = self.slot.value()
        r.slot, r.profile = (None, target) if isinstance(target, str) else (target, None)
        if not r.value:
            self._problem = True
            self.value_hint.setText(self.tr("Type what to look for first."))
            return
        if not r.lighting and not target and not self._has_lights():
            self._problem = True
            self.value_hint.setText(self.tr("Pick a profile for this rule to switch to."))
            return
        if r.trigger != "app" or r.value.lower() != self._also_for:
            r.also = []  # they were another name's: the one a program was chosen by, typed over since
        if self.editing_new:
            self.engine.add(r)
        else:
            self.engine.update(r)
        self._close_editor()

    def _delete(self):
        if self.editing is not None and not self.editing_new:
            rule = next((r for r in self.engine.rules if r.id == self.editing.id), self.editing)
            self.delete(rule)
        self._close_editor()

    def delete(self, rule):
        """Delete a rule; Undo puts it back where it was."""
        index = next((i for i, r in enumerate(self.engine.rules) if r.id == rule.id), len(self.engine.rules))
        self.engine.remove(rule.id)
        if self.toast:
            self.toast(self.tr("Rule “{name}” deleted").format(name=rule.name), lambda: self.engine.insert(rule, index))

    def _close_editor(self):
        self.editing = None
        self.pages.setCurrentIndex(0)
        self._show_rules()

    # ------------------------------------------------------------ choosing a program

    def _picker_page(self):
        """The frame only: the programs are read, and their rows made, when it first opens."""
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)
        head = QHBoxLayout()
        rtl = w.layoutDirection() == Qt.LayoutDirection.RightToLeft
        self.back_btn = QPushButton(self.tr("Back"))
        self.back_btn.setObjectName("Quiet")
        self.back_btn.setIcon(theme.icon("chevron-right" if rtl else "chevron-left"))
        self.back_btn.clicked.connect(self._close_picker)
        head.addWidget(self.back_btn)
        head.addStretch()
        col.addLayout(head)
        title = QLabel(self.tr("Choose a program"))
        title.setObjectName("Title")
        title.setWordWrap(True)
        col.addWidget(title)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText(self.tr("Search your programs"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(theme.icon("search", color=theme.FAINT), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        col.addWidget(self.search)
        ways = QHBoxLayout()  # the two other ways, above the list: it is as long as the programs are many
        ways.setSpacing(8)
        self.browse_btn = ElideButton(self.tr("Browse for a file…"))
        self.browse_btn.setIcon(theme.icon("folder"))
        self.browse_btn.clicked.connect(self._browse)
        ways.addWidget(self.browse_btn, 1)
        self.click_btn = ElideButton(self.tr("Click a window…"))
        self.click_btn.setIcon(theme.icon("crosshair"))
        self.click_btn.clicked.connect(self._click_window)
        ways.addWidget(self.click_btn, 1)
        col.addLayout(ways)
        self.picker_note = muted("")  # what Browse or a click came to, when it's nothing to put in the rule
        self.picker_note.setTextFormat(Qt.TextFormat.PlainText)
        self.picker_note.hide()
        col.addWidget(self.picker_note)
        self.candidates = QVBoxLayout()  # the programs to choose from when several start one file
        col.addLayout(self.candidates)
        self.recent_heading = heading(self.tr("Recently in front"))
        col.addWidget(self.recent_heading)
        self.recent_box = QVBoxLayout()
        col.addLayout(self.recent_box)
        self.recent_list = None
        self.installed_heading = heading(self.tr("Installed programs"))
        col.addWidget(self.installed_heading)
        self.installed_box = QVBoxLayout()
        col.addLayout(self.installed_box)
        self.installed_list = None
        self.no_program = muted(self.tr("No program matches. Open it once, then look under “Recently in "
                                        "front”."), "Faint")
        self.no_program.hide()
        col.addWidget(self.no_program)
        return w

    def _new_for_program(self):
        self.edit(Rule(self.tr("New rule"), "app", ""), new=True)
        self._open_picker()

    def _open_picker(self):
        self._asking += 1  # an answer still on its way was for the last time it was open
        self.click_btn.setEnabled(True)
        self.click_btn.setVisible(self._can_click())
        self._say("")
        self._show_programs()
        self._show_recent()
        now = self.value.text().strip().lower() if self.trigger.value() == "app" else ""
        self.installed_list.set_value(apps.for_class(self._listed, now))  # a check at what the rule has now
        self.recent_list.set_value(now)
        self.search.clear()
        self._filter("")
        self.pages.setCurrentIndex(2)
        self.panel.verticalScrollBar().setValue(0)
        self.search.setFocus()

    def _close_picker(self):
        self._asking += 1
        self.pages.setCurrentIndex(1)
        self.panel.verticalScrollBar().setValue(0)
        self._show_check()

    def _can_click(self):
        """Is KWin there to ask which window gets clicked? Where it isn't, no rule for an app works either."""
        watcher = self.engine.watcher
        return watcher is not None and self._why_not("app") is None and "dbus" not in watcher.errors

    def _rows(self, programs):
        """Rows for programs: icon, name, and the window class in faint text."""
        blank = theme.icon("monitor", color=theme.FAINT, active=theme.FAINT)
        return ActionList([(app, app.name) for app in programs],
                          hints={i: app.classes[0] if app.classes else "" for i, app in enumerate(programs)},
                          icons={i: icon_for(app) or blank for i, app in enumerate(programs)},
                          words={i: " ".join((app.generic, app.id, *app.classes)) for i, app in enumerate(programs)})

    @staticmethod
    def _put(box, widget):
        """A list in its place in the page, instead of the one that was there."""
        if box.count():
            box.itemAt(0).widget().hide()
        clear_layout(box)
        if widget is not None:
            box.addWidget(widget)

    def _show_programs(self):
        """The installed programs, in the app's language. Read each time the picker opens (a few
        milliseconds), so one installed meanwhile is there; the rows and their icons, which take
        longer, are made again only when something changed."""
        found = apps.scan(language=i18n.effective_language(i18n.get_current_language()))
        if found == self._apps and self.installed_list is not None:
            return
        self._apps = found
        # Not the ones that run in a terminal: their window is the terminal's, so no rule could tell
        self._listed = [app for app in found if not app.terminal]
        self._recent = None  # their names come from these programs: shown again
        self.installed_list = self._rows(self._listed)
        self.installed_list.changed.connect(lambda app: self._take(apps.pick(app, self._seen())))
        self._put(self.installed_box, self.installed_list)

    def _seen(self):
        """Every window class that was in front since the app started: those are proven."""
        return [*self.engine.seen_apps, *self.engine.seen_session]

    def _show_recent(self):
        """The windows that were in front lately, by their program's name where a launcher has one."""
        own = own_classes()
        seen = [c for c in self.engine.seen_apps if c.lower() not in own]
        if seen == self._recent and self.recent_list is not None:
            return
        self._recent = seen
        known = [apps.for_class(self._listed, c) for c in seen]
        blank = theme.icon("monitor", color=theme.FAINT, active=theme.FAINT)
        self.recent_list = ActionList(
            [(c, app.name if app else c) for c, app in zip(seen, known)],
            hints={i: c for i, (c, app) in enumerate(zip(seen, known)) if app},
            icons={i: (icon_for(app) if app else app_icon(c)) or blank for i, (c, app) in enumerate(zip(seen, known))},
            words={i: " ".join((c, app.generic if app else "")) for i, (c, app) in enumerate(zip(seen, known))})
        self.recent_list.changed.connect(lambda window_class: self._take(self._found_by_class(window_class)))
        self._put(self.recent_box, self.recent_list)
        self._filter(self.search.text())

    def _filter(self, text):
        """Only the rows that have the searched text in their name, their window class or their kind."""
        left = 0
        for caption, rows in ((self.recent_heading, self.recent_list), (self.installed_heading, self.installed_list)):
            shown = rows.filter(text) if rows is not None else 0
            caption.setVisible(shown > 0)
            if rows is not None:
                rows.setVisible(shown > 0)  # an empty list would still keep its gap
            left += shown
        self.no_program.setVisible(left == 0)

    def _found_by_class(self, window_class):
        """What a window that was really seen gives a rule: its own class first (it is proven), then
        the other names its program's windows can have."""
        window_class = window_class.strip().lower()
        app = apps.for_class(self._listed, window_class)
        also = tuple(c for c in app.classes if c != window_class) if app and not app.steam_appid else ()
        return apps.Found(apps.APP, window_class, also, app.name if app else window_class, app)

    def _say(self, text, candidates=()):
        """A line above the lists, and under it the programs to choose from, if it comes to that."""
        self.picker_note.setText(text)
        self.picker_note.setVisible(bool(text))
        choose = None
        if candidates:
            choose = self._rows(list(candidates))
            choose.changed.connect(lambda app: self._take(apps.pick(app, self._seen())))
        self._put(self.candidates, choose)

    def _take(self, found):
        """Put what was chosen (an apps.Found) in the rule and go back to it; or, when there is
        nothing to put, say why and stay."""
        if self.editing is None:
            return
        kind = found.kind
        if kind == apps.CHOOSE:
            self._say(self.tr("Several programs start this file. Pick the one you mean."), found.candidates)
            return
        if kind == apps.NONE and found.reason == apps.RUNTIME:
            self._say(self.tr("Many programs run through {file}, so it can't tell them apart. Open your program "
                              "once, then pick it from “Recently in front”.").format(file=short(found.name)))
            return
        in_terminal = kind == apps.APP and found.app is not None and found.app.terminal
        if kind not in (apps.APP, apps.GAME, apps.WINDOWS, apps.GUESS) or not found.value or in_terminal:
            self._say(self.tr("G502 Hub can't tell from this file what its window is called. Open the program "
                              "once, then pick it from “Recently in front”."))
            return
        self._asking += 1
        value = found.value.strip()
        if kind == apps.GAME:  # a game from Steam: "A game is running" finds it, whatever its window says
            self.trigger.set_value("game")
            if self.game_box.findData(value) < 0:
                self.game_box.addItem(found.name or value, value)
            self.game_box.setCurrentIndex(self.game_box.findData(value))
            self.editing.also, self._also_for = [], None
        else:
            self.trigger.set_value("app")
            self.editing.also, self._also_for = list(found.also), value.lower()
        self._origin = (kind, value if kind == apps.GAME else value.lower(), found.name or value)
        if kind != apps.GAME:
            self.value.setText(value)
            self.value.setCursorPosition(0)  # a long name shows from its start
        name = self.name.text().strip()
        if found.name and name in self._default_names:
            name = short(found.name)
            self.name.setText(name)
            self._default_names.add(name)
        self._show_value_inputs()
        self.pages.setCurrentIndex(1)
        self.panel.verticalScrollBar().setValue(0)

    def _browse(self):
        """A program picked as a file: a launcher, the file a launcher starts, an .exe…"""
        path, _ = QFileDialog.getOpenFileName(self.panel, self.tr("Choose a program or its launcher"),
                                              self._browse_dir)
        if not path:
            return
        self._browse_dir = os.path.dirname(path)
        self._take(apps.from_file(self._apps or [], path, seen=self._seen(),
                                  language=i18n.effective_language(i18n.get_current_language())))

    def _click_window(self):
        """Ask KWin which window gets clicked next. The answer comes later; the page stays usable."""
        self._asking += 1
        asked = self._asking
        self.click_btn.setEnabled(False)
        self._say(self.tr("Click the program's window now. Esc cancels."))
        system.pick_window(lambda info, error: self._window_clicked(asked, info, error))

    def _window_clicked(self, asked, info, error):
        if asked != self._asking or self.editing is None or self.pages.currentIndex() != 2:
            return  # the picker was left meanwhile, or asked again
        self.click_btn.setEnabled(True)
        if error == system.CANCELLED:
            self._say("")
            return
        if error or not isinstance(info, dict):
            self._say(self.tr("KDE didn't say which window was clicked. Try again, or pick the program from "
                              "the list."))
            return
        window_class = info.get("resourceClass")
        window_class = window_class.strip().lower() if isinstance(window_class, str) else ""
        if info.get("pid") == os.getpid() or window_class in own_classes():
            self._say(self.tr("That was G502 Hub's own window. Press “Click a window…” again, then click "
                              "the program's window."))
        elif not window_class:
            self._say(self.tr("That window doesn't say which program it belongs to, so a rule can't look "
                              "for it."))
        else:
            self._clicked.add(window_class)  # a window by that name is there: the line under it says so
            self._take(self._found_by_class(window_class))

    # ------------------------------------------------------------ page

    def _has_lights(self):
        return bool(self.state.zones) or not self.state.connected

    def refresh(self):
        self._behind = False
        self._show_intro()
        self.slot_names()
        self._show_engine()

    def _show_intro(self):
        self.intro.setText(self.tr("The mouse follows what you do: a game, an app, a video. The first rule that "
                                   "matches wins; when none does, your profile comes back."))

    def profile_name(self, key):
        """What a profile on the computer is called, or None if it's gone."""
        return self.state.name_of(key) if self.state.computer_profile(key) is not None else None

    def slot_names(self, missing=None):
        """Every profile a rule can switch to. missing: one its rule has, listed even if it was deleted."""
        s = self.state
        choices = [(None, self.tr("Don't change"))]
        for n in range(1, (len(s.profiles) or 5) + 1):  # the HERO's 5 until a mouse is read
            profile = s.profile(n) if n <= len(s.profiles) else None
            choices.append((n, self.tr("Slot {value}").format(value=n) +
                            (f" · {profile.label}" if profile and profile.label else "")))
        choices += [(item.id, self.tr("{name} · on this computer").format(name=s.name_of(item.id)))
                    for item in s.computer_profiles()]
        missing = missing or (self.editing.profile if self.editing else None)
        if missing and missing not in [key for key, _ in choices]:
            choices.append((missing, self.tr("A profile that isn't there any more")))
        self.slot.set_choices(choices)
