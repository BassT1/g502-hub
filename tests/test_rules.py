import copy
import json
from dataclasses import replace

from g502hub import rules
from g502hub.context import Context, Game, Media
from g502hub.rules import Rule


def ctx(app="", title="", game=None, media=()):
    return Context(app=app, title=title, pid=None, game=game, media=tuple(media))


def media(title="", url="", status="Playing", identity="Firefox", artist=""):
    return Media(player="firefox", identity=identity, title=title, artist=artist, album="", url=url, status=status)


BRAWL = Game(appid=291550, name="Brawlhalla", pid=42, art=None)


def test_game_rules():
    assert Rule("b", "game", "291550").matches(ctx(game=BRAWL))
    assert Rule("any", "game", rules.ANY_GAME).matches(ctx(game=BRAWL))
    assert not Rule("cs", "game", "730").matches(ctx(game=BRAWL))
    assert not Rule("any", "game", rules.ANY_GAME).matches(ctx())


def test_app_and_title_rules():
    c = ctx(app="firefox", title="Lofi beats - YouTube — Mozilla Firefox")
    assert Rule("ff", "app", "Firefox").matches(c)
    assert not Rule("mpv", "app", "mpv").matches(c)
    assert Rule("yt", "title", "youtube").matches(c)


def test_media_rules_only_while_playing():
    playing = ctx(media=[media("One Piece - Episode 1100", "")])
    paused = ctx(media=[media("One Piece - Episode 1100", "", status="Paused")])
    assert Rule("op", "media", "one piece").matches(playing)
    assert not Rule("op", "media", "one piece").matches(paused)
    assert Rule("yt", "media", "youtube").matches(ctx(media=[media("x", "https://www.youtube.com/watch?v=1")]))


def test_disabled_and_empty_rules_never_match():
    assert not Rule("off", "app", "firefox", enabled=False).matches(ctx(app="firefox"))
    assert not Rule("empty", "title", "").matches(ctx(title="anything"))


def test_first_match_wins():
    rs = [Rule("anime", "media", "one piece"), Rule("yt", "media", "youtube")]
    c = ctx(media=[media("One Piece on YouTube", "https://youtube.com")])
    assert rules.first_match(rs, c).name == "anime"
    assert rules.first_match(rs, ctx()) is None


def test_round_trip_and_bad_entries():
    r = Rule("YouTube", "media", "youtube", lighting="color", color="#ff0000", slot=3)
    assert Rule.from_dict(r.to_dict()) == r
    loaded = rules.load([r.to_dict(), {"name": "x"}, {"name": "y", "trigger": "nope", "value": "z"}])
    assert loaded == [r]
    odd = Rule.from_dict({**r.to_dict(), "lighting": "laser-show"})
    assert odd.lighting is None


def test_an_app_rule_matches_any_of_the_programs_names():
    # Discord's Wayland window says its launcher's id, its X11 window says "discord"
    rule = Rule("Discord", "app", "com.discordapp.discord", also=["Discord", " WebCord "])
    for app in ("com.discordapp.discord", "discord", "webcord", "COM.DiscordApp.Discord", "DISCORD"):
        assert rule.matches(ctx(app=app)), app
    for app in ("", "disc", "discord-canary", "firefox"):
        assert not rule.matches(ctx(app=app)), app
    assert rules.first_match([Rule("ff", "app", "firefox"), rule], ctx(app="discord")) is rule
    assert rule.names() == ["com.discordapp.discord", "discord", "webcord"]  # what a window may say, for the page
    assert Rule("ff", "app", " Firefox ").names() == ["firefox"] and Rule("new", "app", "").names() == []
    assert not replace(rule, enabled=False).matches(ctx(app="discord"))
    assert not replace(rule, value="").matches(ctx(app="discord"))  # as before: nothing to look for, no match
    # the other names are an app rule's only
    c = ctx(app="x", title="discord", game=BRAWL, media=[media("discord")])
    for trigger, value in (("title", "nothing"), ("media", "nothing"), ("game", "730")):
        assert not Rule("r", trigger, value, also=["discord", "291550", "x"]).matches(c)


def test_a_rule_without_other_names_is_as_before():
    rule = Rule("ff", "app", "Firefox")
    assert rule.also == []
    assert rule.matches(ctx(app="firefox")) and not rule.matches(ctx(app="org.mozilla.firefox"))
    assert not rule.matches(ctx(app=""))
    old = {"name": "ff", "trigger": "app", "value": "firefox", "lighting": "color", "color": "#14b4ff",
           "period_ms": 4000, "slot": 2, "profile": None, "enabled": True, "id": "abcd1234"}  # as 1.0.0 saved it
    loaded = Rule.from_dict(old)
    assert loaded.also == [] and loaded.matches(ctx(app="firefox"))
    assert loaded.to_dict() == {**old, "also": []}
    assert rules.load([old]) == [loaded]
    assert all(t.also == [] for t in rules.TEMPLATES)


def test_other_names_round_trip_as_a_plain_list():
    rule = Rule("Dolphin", "app", "org.kde.dolphin", slot=2, also=("dolphin",))  # a tuple, as apps.py gives
    assert rule.also == ["dolphin"] and type(rule.also) is list
    saved = json.loads(json.dumps(rule.to_dict()))
    assert saved["also"] == ["dolphin"] and list(saved)[-1] == "also"
    assert Rule.from_dict(saved) == rule
    assert Rule.from_dict(saved).to_dict() == rule.to_dict()  # what the engine compares each tick
    # copies don't share the list
    for copied in (replace(rule, enabled=False), copy.deepcopy(rule), Rule.from_dict(rule.to_dict())):
        assert copied.also == ["dolphin"] and copied.also is not rule.also
    template = rules.TEMPLATES[0]
    replace(template, id=rules.new_id()).also.append("x")
    assert template.also == []
    # a list put there afterwards is saved and compared the same way
    rule.also = ("Dolphin", "")
    assert rule.to_dict()["also"] == ["Dolphin"] and rule.matches(ctx(app="dolphin"))


def test_malformed_other_names_are_dropped():
    base = Rule("Dolphin", "app", "org.kde.dolphin").to_dict()
    for bad in ("dolphin", 7, None, {"a": 1}, True, 1.5):
        rule = Rule.from_dict({**base, "also": bad})
        assert rule.also == [] and rule.value == "org.kde.dolphin", bad
    mixed = Rule.from_dict({**base, "also": ["dolphin", 7, None, "", "  ", ["x"], {"y": 1}, " kde-dolphin "]})
    assert mixed.also == ["dolphin", "kde-dolphin"]
    assert rules.load([{**base, "also": "dolphin"}, {**base, "also": [1, 2]}]) == [Rule.from_dict(base)] * 2
    # whatever ends up in the field later, matching raises nothing
    for bad in (None, "dolphin", 7, [None, 7, ["dolphin"]]):
        rule = Rule.from_dict(base)
        rule.also = bad
        assert not rule.matches(ctx(app="dolphin")) and rule.matches(ctx(app="org.kde.dolphin"))
        assert rule.to_dict()["also"] == []


def test_descriptions():
    r = Rule("b", "game", "291550", lighting="color", color="#ff0000", slot=2)
    assert r.describe_trigger({"291550": "Brawlhalla"}) == "While Brawlhalla is running"
    assert r.describe_action() == "Color #ff0000, profile slot 2"
    assert Rule("n", "title", "x").describe_action() == "nothing yet"
