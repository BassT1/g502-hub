"""Runs the rules: watches what's happening and applies the first matching rule."""

import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from .. import rules, settings
from ..rules import Rule

TICK_MS = 300
# How long a rule stays on after what it matched goes away. A notification taking the focus for a
# moment then doesn't flip the lights (and the profile) back to the usual ones and back again, nor
# does a song changing or a pause between tracks, which take longer.
# For games, apps and windows the wait is the user's (the slider on the Games & apps page, saved as
# "rule_grace_s"): with a button that closes windows (Alt+F4) on an app's profile, a second press
# during the wait would close the next window, so it can go down to none. GRACE_S is what it is
# until they choose.
GRACE_S = 1.0
GRACE_MAX_S = 3.0
MEDIA_GRACE_S = 3.0
SEEN_SESSION = 512  # window classes remembered since the app started (the newest stay)


def grace_from(value):
    """The wait a settings file or the slider asks for, in seconds: from 0 to GRACE_MAX_S, and the
    usual one for anything that isn't a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:  # true, "1", NaN
        return GRACE_S
    return float(min(max(value, 0), GRACE_MAX_S))


class RulesEngine(QObject):
    changed = Signal()  # the context, the rules or the matching rule changed

    def __init__(self, state, live):
        super().__init__()
        self.state = state
        self.live = live
        saved = settings.load()
        self.rules = rules.load(saved.get("rules"))
        # Read once: from then on the page sets it (set_grace), so no tick reads the file
        self.grace_s = grace_from(saved.get("rule_grace_s"))
        self.watcher = None
        self.context = None
        self.active = None       # the matching Rule
        self.error = None
        self.seen_apps = []    # recently active window classes, newest first
        self.seen_media = []   # recently playing media titles, newest first
        # Every window class that was in front since the app started, lower case, for the editor's
        # "has been in front" line (seen_apps is only the few the menus offer). The oldest first.
        self.seen_session = {}
        self._before = None  # the profile to go back to when a rule that switched profiles ends
        self._ours = None  # the profile that rule switched to
        self._waiting = False  # there's a profile to switch to or go back to, but the mouse isn't there
        self._gone_since = None  # when the active rule stopped matching (it ends after its grace)
        state.resumed = self._show_over
        self._timer = QTimer(self, interval=TICK_MS)
        self._timer.timeout.connect(self._tick)
        # One more look the moment a game, app or window rule's wait is over, so that it ends then
        # and not at the next tick, up to 300 ms later (a wait of 0.1 s would last as long as 0.3 s)
        self._grace_timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._grace_timer.timeout.connect(self._tick)

    def start(self):
        try:
            from ..context import ContextWatcher
        except ImportError as e:
            self.error = f"Can't watch apps and games: {e}"
            return
        self.watcher = ContextWatcher()
        self.watcher.start()
        self._timer.start()

    def stop(self):
        self._timer.stop()
        self._grace_timer.stop()
        if self.watcher is not None:
            self.watcher.stop()

    def set_grace(self, seconds, save=True):
        """How long a game, app or window rule stays on once it no longer matches (save=False:
        while the slider is dragged). A rule waiting right now goes by the new wait from the next tick."""
        self.grace_s = grace_from(seconds)
        if save:
            settings.update(rule_grace_s=self.grace_s)

    # ------------------------------------------------------------ editing

    def save(self):
        settings.update(rules=[r.to_dict() for r in self.rules])
        self.changed.emit()

    def add(self, rule):
        self.rules.append(rule)
        self.save()

    def update(self, rule):
        self.rules = [rule if r.id == rule.id else r for r in self.rules]
        self.save()

    def remove(self, rule_id):
        self.rules = [r for r in self.rules if r.id != rule_id]
        self.save()

    def insert(self, rule, index):
        """Put a rule back at its place in the order (undoing a delete)."""
        self.rules.insert(min(max(index, 0), len(self.rules)), rule)
        self.save()

    def move(self, rule_id, step):
        i = next(n for n, r in enumerate(self.rules) if r.id == rule_id)
        j = min(max(i + step, 0), len(self.rules) - 1)
        self.rules.insert(j, self.rules.pop(i))
        self.save()

    # ------------------------------------------------------------ running

    def _tick(self):
        ctx = self.watcher.current()
        if ctx != self.context:
            self.context = ctx
            self._remember(self.seen_apps, ctx.app)
            self._saw(ctx.app)
            for m in ctx.media:
                if m.status == "Playing":
                    self._remember(self.seen_media, m.title)
            self.changed.emit()
        rule = self._settled(rules.first_match(self.rules, ctx))
        if (rule.to_dict() if rule else None) != (self.active.to_dict() if self.active else None):
            self._switch(rule)
        elif self._waiting and self.state.connected:
            self._show_profile(rule)
        # Recomputed every tick, so e.g. "any game" follows the game that's running; while a rule
        # waits out its grace, it keeps the game it had (no flash of the fallback color)
        game, art = ctx.game, rules.art_for(rule, ctx)
        if self._gone_since is not None and self.live.override:  # waiting out the grace: as it was
            game = game or self.live.override.get("game")
            art = art or self.live.override.get("art")
        self.live.set_override(None if rule is None or not rule.lighting else {
            "lighting": rule.lighting, "color": rule.color, "period_ms": rule.period_ms,
            "game": game, "art": art, "name": rule.name})

    def _settled(self, rule):
        """The rule to apply: the one that matches, but the active one for its grace when
        nothing does (another rule matching takes over at once, and so does turning a rule off)."""
        active = self.active
        if rule is not None or active is None:
            self._gone_since = None
            self._grace_timer.stop()
            return rule
        still_on = any(r.id == active.id and r.enabled for r in self.rules)
        now = time.monotonic()
        media = active.trigger == "media"
        grace = MEDIA_GRACE_S if media else self.grace_s
        just_gone = self._gone_since is None
        if just_gone:
            self._gone_since = now
        if still_on and now - self._gone_since < grace:
            # Only while the ticks run by themselves: a test that calls _tick by hand has its own clock
            if just_gone and not media and self._timer.isActive():
                self._grace_timer.start(round(grace * 1000) + 10)  # a little late rather than too early
            current = next(r for r in self.rules if r.id == active.id)
            return current  # as it is now, should it have been edited meanwhile
        self._gone_since = None
        self._grace_timer.stop()
        return None

    @staticmethod
    def _remember(seen, value, keep=12):
        if value:
            if value in seen:
                seen.remove(value)
            seen.insert(0, value)
            del seen[keep:]

    def _saw(self, app):
        """Note a window class as seen in this session: the newest last, the oldest dropped."""
        app = app.strip().lower()
        if app:
            self.seen_session.pop(app, None)
            self.seen_session[app] = None
            while len(self.seen_session) > SEEN_SESSION:
                del self.seen_session[next(iter(self.seen_session))]

    def target(self, rule):
        """The key of the profile a rule switches to, or None (also when it was deleted)."""
        if rule is None:
            return None
        if rule.profile:
            return rule.profile if self.state.computer_profile(rule.profile) is not None else None
        return rule.slot

    def _show_profile(self, rule):
        """Switch to the profile a rule wants, or back once none does."""
        s, target = self.state, self.target(rule)
        # Not target: until a mouse has been read, nobody knows whether the rule's profile is for it
        wanted = rule is not None and (rule.profile or rule.slot)
        self._waiting = not s.connected and bool(wanted or self._before is not None)
        if not s.connected:
            return
        if target:
            if self._before is None:
                self._before = s.heading_key
            self._ours = target
            if s.heading_key != target:
                s.activate(target, remember=False)
            else:
                s.by_rule = True  # nothing to switch, but it's the rule's from now on
        elif self._before is not None:
            # Go back, unless the user moved to another profile meanwhile, or it's the same one: turning
            # that on again would put its DPI level back to the default
            if s.heading_key == self._ours != self._before:
                if isinstance(self._before, str) and s.computer_profile(self._before) is None:
                    s.leave_computer()  # it was deleted meanwhile
                else:
                    s.activate(self._before, remember=False)
            self._before = None

    def _show_over(self):
        """The user's own profile is on again: the rule that's on shows its profile over it."""
        if self.active is not None:
            self._before = None  # what's on now, not the slot the mouse was left on
            self._show_profile(self.active)

    def _switch(self, rule):
        before, self.active = self.active, rule
        s = self.state
        self._show_profile(rule)
        if rule:
            s.status.emit("ok", self.tr("Rule “{name}” is on").format(name=rule.name))
        elif before:
            s.status.emit("info", self.tr("Rule “{name}” ended").format(name=before.name))
        self.changed.emit()
