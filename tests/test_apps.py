"""The installed programs and what their windows are called (apps.py), on made-up launchers only:
nothing here looks at what this computer has installed."""

import os
import random
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from g502hub import apps
from g502hub.apps import APP, CHOOSE, GAME, GUESS, NONE, RUNTIME, UNKNOWN, WINDOWS

ELF = b"\x7fELF\x02\x01\x01\x00"


def desktop(path, keys=None, after="", **more):
    """Write a launcher. Type and Name are filled in unless given; None leaves a key out."""
    keys = {"Type": "Application", "Name": Path(path).stem, **(keys or {}), **more}
    lines = ["[Desktop Entry]"] + [f"{k}={v}" for k, v in keys.items() if v is not None]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n" + after)
    return path


def program(path, content=b"#!/bin/sh\n"):
    """Write a file that can be run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(0o755)
    return path


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "share" / "applications"


@pytest.fixture
def env(tmp_path):
    """A session on Plasma whose programs lie in <tmp>/bin."""
    (tmp_path / "bin").mkdir()
    return {"HOME": str(tmp_path / "home"), "PATH": str(tmp_path / "bin"), "XDG_CURRENT_DESKTOP": "KDE"}


def ids(found):
    return [a.id for a in found]


# ------------------------------------------------------------ the folders

def test_data_dirs_in_the_order_they_win(tmp_path):
    env = {"HOME": str(tmp_path / "home"), "XDG_DATA_HOME": str(tmp_path / "data"),
           "XDG_DATA_DIRS": f"{tmp_path}/one:{tmp_path}/two:relative/share:"}
    dirs = apps.data_dirs(env)
    assert dirs[:3] == [tmp_path / "data/applications", tmp_path / "one/applications", tmp_path / "two/applications"]
    assert not any("relative" in str(d) for d in dirs)
    # where Flatpak and snap put their launchers, though the session's list doesn't name them
    assert dirs[3:] == [tmp_path / "data/flatpak/exports/share/applications",
                        Path("/var/lib/flatpak/exports/share/applications"),
                        Path("/var/lib/snapd/desktop/applications")]


def test_data_dirs_defaults_and_no_folder_twice(tmp_path):
    home = tmp_path / "home"
    dirs = apps.data_dirs({"HOME": str(home)})
    assert dirs[0] == home / ".local/share/applications"
    real = {os.path.realpath(d) for d in dirs}  # /usr/local/share may be a link to /usr/share somewhere
    assert {os.path.realpath("/usr/local/share/applications"), os.path.realpath("/usr/share/applications")} <= real
    assert home / ".local/share/flatpak/exports/share/applications" in dirs
    listed = apps.data_dirs({"HOME": str(home), "XDG_DATA_DIRS":
                             f"/var/lib/flatpak/exports/share:{tmp_path}/x:{tmp_path}/x/:/var/lib/snapd/desktop"})
    assert len(listed) == len(set(listed)) == 5
    assert listed.index(Path("/var/lib/flatpak/exports/share/applications")) == 1  # where the session put it
    # a data folder that isn't a full path is not one
    assert apps.data_dirs({"HOME": str(home), "XDG_DATA_HOME": "data"})[0] == home / ".local/share/applications"


# ------------------------------------------------------------ what a launcher shows

def test_scan_lists_what_a_launcher_shows(folder, env):
    desktop(folder / "shown.desktop")
    desktop(folder / "nodisplay.desktop", NoDisplay="true")
    desktop(folder / "hidden.desktop", Hidden="True")
    desktop(folder / "link.desktop", Type="Link", URL="https://example.org")
    desktop(folder / "untyped.desktop", Type=None)
    desktop(folder / "gnome-only.desktop", OnlyShowIn="GNOME;Unity;")
    desktop(folder / "kde-only.desktop", OnlyShowIn="XFCE;KDE;")
    desktop(folder / "not-kde.desktop", NotShowIn="KDE;")
    desktop(folder / "not-gnome.desktop", NotShowIn="GNOME;")
    (folder / "notes.txt").write_text("[Desktop Entry]\nType=Application\nName=Not a launcher\n")
    assert ids(apps.scan([folder], env)) == ["kde-only", "not-gnome", "shown"]
    # the desktop is a list on some systems
    gnome = {**env, "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}
    assert ids(apps.scan([folder], gnome)) == ["gnome-only", "not-kde", "shown"]
    # nobody said which desktop this is: nothing is hidden for its sake
    assert ids(apps.scan([folder], {**env, "XDG_CURRENT_DESKTOP": ""})) == \
        ["gnome-only", "kde-only", "not-gnome", "not-kde", "shown"]


def test_the_first_folder_wins(tmp_path, env):
    mine, system = tmp_path / "mine/applications", tmp_path / "system/applications"
    desktop(mine / "editor.desktop", Name="My editor")
    desktop(system / "editor.desktop", Name="The system's editor")
    desktop(mine / "gone.desktop", Hidden="true")
    desktop(system / "gone.desktop", Name="Hidden by the user")
    desktop(mine / "broken.desktop").write_bytes(b"")
    desktop(system / "broken.desktop", Name="Hidden by an empty file")
    desktop(system / "other.desktop", Name="Only in the system")
    (mine / "linked.desktop").symlink_to(mine / "nowhere.desktop")  # a link to nothing is no launcher
    desktop(system / "linked.desktop", Name="Not hidden by a broken link")
    found = apps.scan([mine, system], env)
    assert [(a.id, a.name) for a in found] == [("editor", "My editor"), ("linked", "Not hidden by a broken link"),
                                               ("other", "Only in the system")]
    assert found[0].path == str(mine / "editor.desktop")


def test_id_of_a_launcher_in_a_subfolder(folder, env):
    desktop(folder / "wine/Programs/Foo.desktop")
    desktop(folder / "kde/org.example.tool.desktop")
    assert sorted(ids(apps.scan([folder], env))) == ["kde-org.example.tool", "wine-Programs-Foo"]


def test_localized_names(folder, env):
    names = {"Name": "Files", "Name[de]": "Dateien", "Name[de_DE]": "Dateien (DE)", "Name[pt_BR]": "Arquivos",
             "Name[sr@latin]": "Fajlovi", "GenericName": "File Manager", "GenericName[de]": "Dateiverwaltung"}
    desktop(folder / "files.desktop", names)

    def name(language, **more):
        return apps.scan([folder], {**env, **more}, language)[0].name

    assert name("de_DE.UTF-8") == "Dateien (DE)"
    assert name("de_AT.UTF-8") == name("de") == name("de-CH") == "Dateien"
    assert name("pt_BR") == "Arquivos" and name("pt_PT") == "Files"
    assert name("sr_RS@latin") == "Fajlovi"
    assert name("C") == name("POSIX") == name("") == name("en_US") == "Files"
    assert apps.scan([folder], env, "de")[0].generic == "Dateiverwaltung"
    # no language passed in: the session's
    assert name(None, LANG="de_DE.UTF-8") == "Dateien (DE)"
    assert name(None, LANG="de_DE.UTF-8", LC_MESSAGES="pt_BR.UTF-8") == "Arquivos"
    assert name(None) == "Files"


def test_names_sort_without_regard_to_case_and_fall_back_to_the_id(folder, env):
    for file, name in (("c", "banana"), ("a", "Cherry"), ("b", "apple"), ("z", "Äpfel"), ("nameless", None)):
        desktop(folder / f"{file}.desktop", Name=name)
    desktop(folder / "spaced.desktop", Name=r"Two\swords\nand a line")
    assert [a.name for a in apps.scan([folder], env)] == \
        ["apple", "banana", "Cherry", "nameless", "Two words and a line", "Äpfel"]


def test_only_the_main_group_counts(folder, env):
    desktop(folder / "browser.desktop", Name="Browser", Exec="browser %U",
            after="\n[Desktop Action private]\nName=New private window\nExec=other --private\nNoDisplay=true\n"
                  "StartupWMClass=other\n")
    (folder / "late.desktop").write_text("# a comment\n\n[Something Else]\nName=Wrong\n\n[Desktop Entry]\n"
                                         "Type = Application\nName = Late group\nExec=late\n")
    (folder / "bom.desktop").write_bytes("\ufeff[Desktop Entry]\r\nType=Application\r\nName=With a mark\r\n".encode())
    found = {a.id: a for a in apps.scan([folder], env)}
    assert (found["browser"].name, found["browser"].program, found["browser"].wmclass) == ("Browser", "browser", "")
    assert found["late"].name == "Late group" and found["bom"].name == "With a mark"
    assert apps.parse_desktop(folder / "late.desktop") == {"Type": "Application", "Name": "Late group", "Exec": "late"}


def test_tryexec_must_be_there(folder, env, tmp_path):
    program(tmp_path / "bin/here")
    (tmp_path / "bin/not-a-program").write_text("x")
    desktop(folder / "here.desktop", TryExec="here")
    desktop(folder / "full-path.desktop", TryExec=str(tmp_path / "bin/here"))
    desktop(folder / "gone.desktop", TryExec="gone")
    desktop(folder / "gone-path.desktop", TryExec=str(tmp_path / "bin/gone"))
    desktop(folder / "no-bit.desktop", TryExec="not-a-program")
    assert ids(apps.scan([folder], env)) == ["full-path", "here"]
    assert ids(apps.scan([folder], {**env, "PATH": str(tmp_path / "elsewhere")})) == ["full-path"]


# ------------------------------------------------------------ Exec

@pytest.mark.parametrize("line, args", [
    ("foo %U", ["foo"]),
    ("foo --open=%f %F %i %c %k", ["foo", "--open="]),
    ("foo 100%% --pct=%%d", ["foo", "100%", "--pct=%d"]),
    ('"/opt/My App/run" --title "Two words" %u', ["/opt/My App/run", "--title", "Two words"]),
    (r'sh -c "echo \\"hi\\""', ["sh", "-c", 'echo "hi"']),
    ('foo "an open quote', ["foo", '"an', "open", "quote"]),
    ("", []),
])
def test_exec_arguments(line, args):
    assert apps.split_exec(line) == args


@pytest.mark.parametrize("line, expected", [
    ("konsole", ("konsole", "konsole", "")),
    ("konsole -e top", ("konsole", "", "")),  # a terminal running something: the window isn't Konsole's own
    ("kate -b %U", ("kate", "kate", "")),
    ("/usr/bin/google-chrome-stable %U", ("/usr/bin/google-chrome-stable", "google-chrome-stable", "")),
    ('"/opt/My App/run" --flag %U', ("/opt/My App/run", "run", "")),
    ("env GDK_BACKEND=x11 FOO=1 /usr/bin/bar %U", ("/usr/bin/bar", "bar", "")),
    ("/usr/bin/env -u SESSION_MANAGER -i A=b bar", ("bar", "bar", "")),
    ("env BAMF_DESKTOP_FILE_HINT=/var/lib/snapd/desktop/applications/firefox_firefox.desktop /snap/bin/firefox %u",
     ("/snap/bin/firefox", "firefox", "")),
    ("/usr/bin/flatpak run --branch=stable --arch=x86_64 --command=discord --file-forwarding "
     "com.discordapp.Discord @@u %U @@", ("/usr/bin/flatpak", "discord", "")),
    ("flatpak run --command /app/bin/tool org.example.Tool", ("flatpak", "tool", "")),
    ("flatpak run --command=sh org.example.Tool", ("flatpak", "", "")),
    ("flatpak run org.example.Tool", ("flatpak", "", "")),
    ("steam steam://rungameid/123", ("steam", "", "123")),
    ("env SOME=1 /usr/bin/steam -silent steam://rungameid/4000 %U", ("/usr/bin/steam", "", "4000")),
    # a non-Steam game added to Steam: the shortcut's id, from the top half of the 64-bit number Steam writes
    ("steam steam://rungameid/11651590501294931968", ("steam", "", "2712847316")),
    ("steam steam://rungameid/4294967296", ("steam", "", "1")),
    ("steam steam://rungameid/4294967295", ("steam", "", "4294967295")),
    ("steam steam://rungameid/000730", ("steam", "", "730")),  # as a running game's id reads
    ("steam steam://rungameid/0", ("steam", "", "")),  # no game has these: Steam, given something to open
    ("steam steam://rungameid/99999999999999999999", ("steam", "", "")),
    ("steam steam://rungameid/" + "9" * 5000, ("steam", "", "")),
    ("steam steam://rungameid/\uff17\uff13\uff10", ("steam", "", "")),  # digits, but not the ones an id has
    ("steam %U", ("steam", "steam", "")),  # Steam itself
    ("python3 /opt/tool/main.py", ("python3", "", "")),
    ("/usr/bin/python3.14 -m tool", ("/usr/bin/python3.14", "", "")),
    ("java -jar /opt/tool/tool.jar", ("java", "", "")),
    ("wine64 /games/Game.exe", ("wine64", "", "")),
    (r'env WINEPREFIX="/home/u/.wine" wine C:\\\\windows\\\\command\\\\start.exe /Unix /home/u/Foo.lnk',
     ("wine", "", "")),
    ("sh -c 'exec foo'", ("sh", "", "")),
    ("xdg-open https://example.org", ("xdg-open", "", "")),
    ("qdbus6 org.kde.Something /Path", ("qdbus6", "", "")),
    ("systemsettings kcm_kscreen", ("systemsettings", "", "")),
    ("/opt/google/chrome/google-chrome --profile-directory=Default --app-id=abcdef",
     ("/opt/google/chrome/google-chrome", "", "")),  # a web app in the browser's window
    ("/home/u/Apps/Tool-1.2-x86_64.AppImage %U", ("/home/u/Apps/Tool-1.2-x86_64.AppImage", "", "")),
    # given something to run or open: its window may be called as other programs' windows are too
    ("gjs /usr/share/tool/main.js", ("gjs", "", "")),
    ("qml6 /opt/tool/main.qml", ("qml6", "", "")),
    ("gapplication launch org.example.Tool", ("gapplication", "", "")),
    ("ghostty -e top", ("ghostty", "", "")),
    ("xvfb-run tool", ("xvfb-run", "", "")),
    ("nvidia-offload /opt/game/run", ("nvidia-offload", "", "")),
    ("python3.14t /opt/tool/main.py", ("python3.14t", "", "")),
    ("firefox --new-window https://example.org", ("firefox", "", "")),
    ("gjs", ("gjs", "gjs", "")),  # alone, or with options only, it is itself
    ("tool --profile=work --fullscreen %U", ("tool", "tool", "")),
    ("tool -- %U", ("tool", "tool", "")),
    ('foo "an open quote', ("foo", "", "")),
    ("env A=1", ("", "", "")),
    ("%U", ("", "", "")),
    ("", ("", "", "")),
])
def test_exec_program(line, expected):
    assert apps.exec_program(line) == expected


def test_runtimes_by_any_version():
    for name in ("python", "python3", "python3.14", "/usr/bin/python3.14", "wine64", "wine-9.0", "Java", "node22",
                 "electron37", "qdbus6", "kioclient6", "sh", "flatpak", "python3.14t", "/usr/bin/python3.13t",
                 "pythonw", "Python3T"):
        assert apps.is_runtime(name), name
    for name in ("konsole", "firefox", "gimp-2.10", "k3b", "blender-4.2", "steam", "shotwell", "", "pythont",
                 "javat", "sht"):
        assert not apps.is_runtime(name), name


def test_window_names_that_many_programs_share():
    for name in ("python3", "Python3.14", " electron ", "java", "wine64", "steam_app_default", "steam_app_0",
                 "Steam_Proton"):
        assert apps.is_shared(name), name
    for name in ("org.kde.kate", "kate", "steam_app_570", "steam_app_01", "steam", "konsole", "game.exe", "", None, 7):
        assert not apps.is_shared(name), name
    assert not any(apps.is_shared(value) for _, value, _ in GROUND_TRUTH)  # none of the user's working rules


# ------------------------------------------------------------ the window classes to expect

# The ten launchers behind the user's ten working rules: (file, the rule's value, the launcher's keys).
# The keys are the real launchers', shortened.
GROUND_TRUTH = [
    ("google-chrome", "google-chrome", {
        "Name": "Google Chrome", "GenericName": "Web Browser", "GenericName[de]": "Web-Browser",
        "Exec": "/usr/bin/google-chrome-stable %U", "StartupWMClass": "google-chrome", "Icon": "google-chrome"}),
    ("org.mozilla.firefox", "org.mozilla.firefox", {
        "Name": "Firefox", "GenericName": "Web Browser", "Exec": "firefox %u", "Icon": "firefox"}),
    ("org.kde.dolphin", "org.kde.dolphin", {
        "Name": "Dolphin", "Exec": "dolphin %u", "Icon": "org.kde.dolphin", "GenericName": "File Manager",
        "GenericName[de]": "Dateiverwaltung", "StartupWMClass": "dolphin"}),
    ("org.kde.konsole", "org.kde.konsole", {
        "Name": "Konsole", "TryExec": "konsole", "Exec": "konsole", "Icon": "utilities-terminal",
        "GenericName": "Terminal", "StartupWMClass": "konsole"}),
    ("systemsettings", "systemsettings", {
        "Name": "System Settings", "Name[de]": "Systemeinstellungen", "Exec": "systemsettings",
        "Icon": "preferences-system", "OnlyShowIn": "KDE;"}),
    ("org.kde.gwenview", "org.kde.gwenview", {
        "Name": "Gwenview", "GenericName": "Image Viewer", "Exec": "gwenview %U", "Icon": "gwenview"}),
    ("org.kde.okular", "org.kde.okular", {
        "Name": "Okular", "GenericName": "Document Viewer", "Exec": "okular %U", "Icon": "okular",
        "StartupWMClass": "okular"}),
    ("org.kde.kwrite", "org.kde.kwrite", {
        "Name": "KWrite", "GenericName": "Text Editor", "Exec": "kwrite %U", "Icon": "kwrite",
        "StartupWMClass": "kwrite"}),
    ("org.kde.kate", "org.kde.kate", {
        "Name": "Kate", "GenericName": "Advanced Text Editor", "Exec": "kate -b %U", "Icon": "kate",
        "StartupWMClass": "kate"}),
    ("org.kde.spectacle", "org.kde.spectacle", {
        "Name": "Spectacle", "GenericName": "Screenshot Capture Utility", "Exec": "/usr/bin/spectacle",
        "Icon": "spectacle", "DBusActivatable": "true"}),
]
ACTIONS = "\n[Desktop Action new-window]\nName=New Window\nExec=something-else --new-window\nStartupWMClass=wrong\n"


@pytest.fixture
def installed(folder, env, tmp_path):
    """The ten launchers, scanned."""
    for file, _, keys in GROUND_TRUTH:
        desktop(folder / f"{file}.desktop", keys, after=ACTIONS)
    program(tmp_path / "bin/konsole")  # Konsole's launcher asks for it (TryExec)
    return apps.scan([folder], env, "de")


def test_the_first_class_is_what_the_users_working_rules_have(installed):
    by_id = {a.id: a for a in installed}
    assert len(installed) == len(GROUND_TRUTH) == 10
    for file, rule_value, _ in GROUND_TRUTH:
        assert by_id[file].classes[0] == rule_value
        assert apps.pick(by_id[file]).value == rule_value
    assert by_id["systemsettings"].name == "Systemeinstellungen"


def test_at_most_one_other_name(installed):
    classes = {a.id: a.classes for a in installed}
    assert classes == {
        "google-chrome": ("google-chrome",),  # its StartupWMClass is the id; the program's name isn't used
        "org.mozilla.firefox": ("org.mozilla.firefox", "firefox"),  # no StartupWMClass: the program's name
        "org.kde.dolphin": ("org.kde.dolphin", "dolphin"),
        "org.kde.konsole": ("org.kde.konsole", "konsole"),
        "systemsettings": ("systemsettings",),
        "org.kde.gwenview": ("org.kde.gwenview", "gwenview"),
        "org.kde.okular": ("org.kde.okular", "okular"),
        "org.kde.kwrite": ("org.kde.kwrite", "kwrite"),
        "org.kde.kate": ("org.kde.kate", "kate"),
        "org.kde.spectacle": ("org.kde.spectacle", "spectacle"),
    }


def test_classes_of_the_odd_ones(folder, env):
    desktop(folder / "com.discordapp.Discord.desktop", Name="Discord", StartupWMClass="discord",
            Exec="/usr/bin/flatpak run --arch=x86_64 --command=com.discordapp.Discord com.discordapp.Discord @@u %U @@")
    desktop(folder / "java-25-openjdk-jconsole.desktop", Name="JConsole",
            Exec="/usr/lib/jvm/java-25-openjdk/bin/jconsole", StartupWMClass="sun-tools-jconsole-JConsole")
    desktop(folder / "wine/Programs/Maker/Game Launcher.desktop", Name="Game Launcher",
            StartupWMClass="game launcher.exe",
            Exec=r'env WINEPREFIX="/home/u/.wine" wine C:\\\\windows\\\\command\\\\start.exe /Unix /home/u/G.lnk')
    desktop(folder / "wine-notepad.desktop", Name="Notepad", Exec="wine notepad", StartupWMClass="notepad.exe")
    desktop(folder / "wine/Programs/Bare.desktop", Name="No class", Exec="wine bare.exe")
    desktop(folder / "office-writer.desktop", Name="Writer", Exec="office --writer %U")
    desktop(folder / "office-calc.desktop", Name="Calc", Exec="Office --calc %U")
    desktop(folder / "org.example.Tool.desktop", Name="Tool", Exec="python3 /opt/tool/main.py")
    desktop(folder / "top.desktop", Name="Top", Exec="konsole -e top")
    desktop(folder / "htop.desktop", Name="Htop", Exec="htop", Terminal="true")
    desktop(folder / "Counter-Strike 2.desktop", Name="Counter-Strike 2", Exec="steam steam://rungameid/730")
    found = {a.name: a for a in apps.scan([folder], env)}
    classes = {name: a.classes for name, a in found.items()}
    assert classes == {
        "Discord": ("com.discordapp.discord", "discord"),  # the id says the Wayland window, the other the X11 one
        "JConsole": ("java-25-openjdk-jconsole", "sun-tools-jconsole-jconsole"),
        "Game Launcher": ("game launcher.exe", "wine-programs-maker-game launcher"),  # written by Wine: the exe first
        "Notepad": ("notepad.exe", "wine-notepad"),
        "No class": ("wine-programs-bare",),  # wine is a runtime: nothing to add
        "Writer": ("office-writer",),  # two launchers start "office": its name tells neither apart
        "Calc": ("office-calc",),
        "Tool": ("org.example.tool",),
        "Top": ("top",),
        "Htop": ("htop",),
        "Counter-Strike 2": ("steam_app_730",),  # what Proton calls its window
    }
    assert found["Htop"].terminal and not found["Top"].terminal
    assert found["Counter-Strike 2"].steam_appid == "730" and found["Discord"].steam_appid == ""
    assert all(c == c.lower() for names in classes.values() for c in names)


def test_a_program_run_through_a_helper_isnt_called_by_the_helpers_name(folder, env):
    from g502hub.rules import Rule
    desktop(folder / "tool.desktop", Name="Tool", Exec="gjs /usr/share/tool/main.js")  # the only one through gjs
    desktop(folder / "notes.desktop", Name="Notes", Exec="python3.14t /opt/notes/main.py")
    desktop(folder / "player.desktop", Name="Player", Exec="ghostty -e player")
    desktop(folder / "sheet.desktop", Name="Sheet", Exec="pythonw")
    desktop(folder / "viewer.desktop", Name="Viewer", Exec="viewer --fullscreen %U")
    found = {a.name: a for a in apps.scan([folder], env)}
    assert {name: (a.program, a.classes) for name, a in found.items()} == {
        "Tool": ("", ("tool",)), "Notes": ("", ("notes",)), "Player": ("", ("player",)), "Sheet": ("", ("sheet",)),
        "Viewer": ("viewer", ("viewer",))}
    # another program through the same helper was in front: that says nothing about this one
    tool = apps.pick(found["Tool"], seen=["gjs"])
    assert (tool.kind, tool.value, tool.also) == (APP, "tool", ())
    rule = Rule("Tool", "app", tool.value, also=list(tool.also))
    assert not any(rule.matches(SimpleNamespace(app=other)) for other in ("gjs", "python3.14t", "ghostty"))
    assert apps.for_class(found.values(), "gjs") is None


def test_pick(installed, folder, env):
    dolphin = next(a for a in installed if a.id == "org.kde.dolphin")
    found = apps.pick(dolphin)
    assert (found.kind, found.value, found.also, found.name, found.app) == \
        (APP, "org.kde.dolphin", ("dolphin",), "Dolphin", dolphin)
    # a class that was in front lately is proven: it becomes the value
    assert apps.pick(dolphin, seen=["kate", "Dolphin"]).value == "dolphin"
    assert apps.pick(dolphin, seen=["kate", "Dolphin"]).also == ("org.kde.dolphin",)
    assert apps.pick(dolphin, seen=["org.kde.dolphin", "dolphin", None]).value == "org.kde.dolphin"
    desktop(folder / "cs2.desktop", Name="Counter-Strike 2", Exec="steam steam://rungameid/730")
    game = apps.pick(next(a for a in apps.scan([folder], env) if a.id == "cs2"), seen=["steam_app_730"])
    assert (game.kind, game.value, game.also, game.name) == (GAME, "730", (), "Counter-Strike 2")
    assert apps.pick(apps.App("", "Nothing")).kind == NONE


def test_a_non_steam_games_shortcut_gives_the_id_its_running_game_has(folder, env):
    from g502hub import context
    from g502hub.rules import Rule
    game_id = (2712847316 << 32) | 0x02000000  # what Steam writes in the shortcut it puts on the desktop
    desktop(folder / "My Emulator.desktop", Name="My Emulator", Exec=f"steam steam://rungameid/{game_id}")
    desktop(folder / "cs2.desktop", Name="Counter-Strike 2", Exec="steam steam://rungameid/730")
    emulator, cs2 = sorted(apps.scan([folder], env), key=lambda a: a.id)
    running, is_shortcut = context.parse_environ(b"SteamAppId=0\0SteamGameId=%d\0" % game_id)
    assert is_shortcut and emulator.steam_appid == str(running) == "2712847316" and emulator.steam_shortcut
    assert emulator.classes == ()  # Proton doesn't call its window by this id
    found = apps.pick(emulator, seen=["steam_app_2712847316"])
    assert (found.kind, found.value, found.also, found.name) == (GAME, "2712847316", (), "My Emulator")
    front = context.Context(app="steam_app_default", title="", pid=None, media=(), game=context.Game(
        appid=running, name="My Emulator", pid=1, art=None))
    assert Rule("My Emulator", "game", found.value).matches(front)
    assert apps.from_file([], folder / "My Emulator.desktop", env).value == "2712847316"  # browsed for, too
    assert (cs2.steam_appid, cs2.steam_shortcut, cs2.classes) == ("730", False, ("steam_app_730",))
    assert apps.for_class([emulator, cs2], "steam_app_2712847316") is None
    assert apps.for_class([emulator, cs2], "steam_app_730") is cs2


def test_for_class(folder, env):
    desktop(folder / "org.kde.dolphin.desktop", Name="Dolphin", Exec="dolphin %u", StartupWMClass="dolphin")
    desktop(folder / "dolphin.desktop", Name="Dolphin the emulator", Exec="dolphin-emu", StartupWMClass="dolphin-emu")
    desktop(folder / "a-first.desktop", Name="A first", Exec="kate", StartupWMClass="Editor")
    desktop(folder / "editor.desktop", Name="Z editor", Exec="editor")
    desktop(folder / "b-program.desktop", Name="B program", Exec="Viewer")
    desktop(folder / "z-class.desktop", Name="Z class", Exec="z", StartupWMClass="viewer")
    desktop(folder / "office-writer.desktop", Name="Writer", Exec="office --writer")
    desktop(folder / "office-calc.desktop", Name="Calc", Exec="office --calc")
    desktop(folder / "cs2.desktop", Name="Counter-Strike 2", Exec="steam steam://rungameid/730")
    found = apps.scan([folder], env)

    def name(window_class):
        app = apps.for_class(found, window_class)
        return app and app.name

    assert name("org.kde.dolphin") == "Dolphin"
    assert name("dolphin") == "Dolphin the emulator"  # an id, before the other one's StartupWMClass
    assert name("editor") == "Z editor"  # an id, before a StartupWMClass earlier in the list
    assert name("viewer") == "Z class"  # a StartupWMClass, before a program's name earlier in the list
    assert name("kate") == "A first"  # the program's name, when nothing else has it
    assert name("ORG.KDE.Dolphin") == "Dolphin"  # in any case
    assert name(" Dolphin-Emu ") == name("DOLPHIN-EMU") == "Dolphin the emulator"
    assert name("office") is None  # two programs are started by it: which one is in front isn't known
    assert name("steam_app_730") == "Counter-Strike 2"
    assert name("never-seen") is None and name("") is None and name(None) is None
    assert apps.for_class([], "dolphin") is None


# ------------------------------------------------------------ files that are no launchers

def test_odd_files_and_folders_raise_nothing(folder, env, tmp_path):
    desktop(folder / "good.desktop")
    (folder / "empty.desktop").write_bytes(b"")
    (folder / "binary.desktop").write_bytes(bytes(range(256)) * 40)
    (folder / "half-binary.desktop").write_bytes(b"[Desktop Entry]\nType=Application\nName=Half\n\x00\x01\x02\xff")
    (folder / "utf16.desktop").write_bytes("[Desktop Entry]\nType=Application\nName=Wide\n".encode("utf-16"))
    (folder / "latin1.desktop").write_bytes("[Desktop Entry]\nType=Application\nName=Caf\xe9\n".encode("latin-1"))
    (folder / "no-group.desktop").write_text("Type=Application\nName=No group\n")
    (folder / "other-group.desktop").write_text("[KDE Desktop Entry]\nType=Application\nName=Old\n")
    (folder / "lines.desktop").write_text("[Desktop Entry]\n=\n==\nType\n[\nName=Cut off\n")
    (folder / "quote.desktop").write_text('[Desktop Entry]\nType=Application\nName=Quote\nExec="unclosed %U\n')
    (folder / ".desktop").write_text("[Desktop Entry]\nType=Application\nName=No file name\n")
    (folder / "a-folder.desktop").mkdir()
    (folder / "dangling.desktop").symlink_to(folder / "nowhere.desktop")
    (folder / "linked.desktop").symlink_to(folder / "good.desktop")
    os.mkfifo(folder / "pipe.desktop")  # reading it would never end
    unreadable = desktop(folder / "unreadable.desktop")
    unreadable.chmod(0)
    try:
        found = apps.scan([folder, tmp_path / "missing", folder / "good.desktop", tmp_path / "share"], env)
    finally:
        unreadable.chmod(0o644)
    names = {a.id: a.name for a in found}
    assert {"good": "good", "linked": "good", "quote": "Quote", "latin1": "Caf\ufffd"}.items() <= names.items()
    assert set(names) <= {"good", "linked", "quote", "latin1", "unreadable", "applications-good",
                          "applications-linked", "applications-quote", "applications-latin1",
                          "applications-unreadable"}
    for odd in ("empty", "binary", "half-binary", "utf16", "no-group", "pipe", "dangling", "missing", "a-folder"):
        assert apps.parse_desktop(folder / f"{odd}.desktop") == {}
        assert apps.from_file(found, folder / f"{odd}.desktop", env).kind == NONE
    assert apps.scan([], env) == [] and apps.scan([tmp_path / "missing"], env) == []


def test_folders_that_link_to_themselves(folder, env, tmp_path):
    desktop(folder / "top.desktop")
    desktop(folder / "sub/inner.desktop")
    (folder / "self").symlink_to(folder)
    (folder / "sub/up").symlink_to("..")
    (folder / "sub/again").symlink_to(folder / "sub")
    elsewhere = tmp_path / "elsewhere"
    desktop(elsewhere / "linked-in.desktop")
    (folder / "more").symlink_to(elsewhere)
    (elsewhere / "back").symlink_to(folder)
    assert sorted(ids(apps.scan([folder], env))) == ["more-linked-in", "sub-inner", "top"]  # each one once


def test_a_huge_tree_is_cut_short(folder, env, monkeypatch):
    deep = folder
    for level in range(12):
        deep = deep / f"l{level}"
        desktop(deep / "x.desktop", Name=f"level {level}")
    assert len(apps.scan([folder], env)) == apps.MAX_DEPTH
    for n in range(60):
        desktop(folder / f"many{n:02}.desktop")
    monkeypatch.setattr(apps, "MAX_ENTRIES", 25)
    assert 0 < len(apps.scan([folder], env)) <= 25
    big = desktop(folder / "big.desktop", Name="Big", Comment="x" * 5000)
    monkeypatch.setattr(apps, "MAX_ENTRIES", 20000)
    monkeypatch.setattr(apps, "MAX_BYTES", 64)
    assert apps.parse_desktop(big) == {"Type": "Application", "Name": "Big", "Comment": "x" * 14}


def test_garbage_raises_nothing(folder, env, tmp_path):
    rng = random.Random(502)
    pieces = ["[Desktop Entry]", "Type=Application", "Name=", "Exec=", "TryExec=", "StartupWMClass=", "\\", '"', "'",
              "%", "%%", "%U", "=", "[", "]", "\n", "\n", "\n", " ", "env", "flatpak run --command=",
              "steam://rungameid/",
              "wine", "é", "\ud7ff", "\t", "#", ";", "OnlyShowIn=", "NotShowIn=", "Terminal=true", "Name[de]=", "/",
              "konsole -e", "\\\\", "\\s", "$(", "`", "--app-id=", "9" * 30, "a.AppImage", "x" * 300]
    for n in range(150):
        text = "".join(rng.choice(pieces) for _ in range(rng.randrange(1, 60)))
        (folder / f"sub{n % 3}").mkdir(parents=True, exist_ok=True)
        (folder / f"sub{n % 3}" / f"g{n}.desktop").write_text("[Desktop Entry]\nType=Application\n" * (n % 2) + text)
    found = apps.scan([folder], env, "de")
    for app in found:
        assert all(isinstance(c, str) and c == c.lower() and c for c in app.classes)
        assert apps.pick(app, seen=["x"]).kind in (APP, GAME, NONE)
        assert apps.for_class(found, app.classes[0] if app.classes else "") in found + [None]
        assert apps.from_file(found, app.path, env).kind in (APP, GAME, NONE)
    for n in range(150):
        apps.from_file(found, folder / f"sub{n % 3}" / f"g{n}.desktop", env)
        apps.exec_program("".join(rng.choice(pieces) for _ in range(rng.randrange(1, 30))))


def test_a_huge_line_costs_no_time(folder, env):
    desktop(folder / "digits.desktop", Exec="9" * 200_000 + "x %U")
    desktop(folder / "quoted.desktop", Exec='"' + "a b %% \\\\ " * 40_000 + '" %U', Name="n " * 100_000)
    desktop(folder / "many.desktop", Exec="env " + "A=1 " * 50_000 + "tool")
    start = time.perf_counter()
    found = {a.id: a for a in apps.scan([folder], env)}
    assert time.perf_counter() - start < 1
    assert len(found) == 3 and found["many"].program == "" and len(found["digits"].program) < 10_000
    assert apps.from_file(list(found.values()), folder / "digits.desktop", env).kind == APP
    assert not apps.is_runtime("9" * 200_000 + "x") and apps.is_runtime("python" + "9" * 200_000)


def test_scanning_300_launchers_is_quick(folder, env):
    languages = ["de", "es", "fr", "it", "pl", "pt_BR", "tr", "ru", "ar", "ja", "ko", "zh_CN"] * 5
    for n in range(300):
        keys = {"Name": f"Program {n}", "Exec": f"program{n} %U", "Icon": f"program{n}", "StartupWMClass": f"p{n}"}
        keys.update({f"Name[{lang}{i}]": f"Programm {n} {lang}" for i, lang in enumerate(languages)})
        keys.update({f"Comment[{lang}{i}]": "Ein Programm " * 6 for i, lang in enumerate(languages)})
        desktop(folder / ("sub" if n % 10 == 0 else "") / f"org.example.p{n}.desktop", keys, after=ACTIONS)
    took = []
    for _ in range(3):
        start = time.perf_counter()
        found = apps.scan([folder], env, "de_DE.UTF-8")
        took.append(time.perf_counter() - start)
    assert len(found) == 300
    assert min(took) < 0.5


# ------------------------------------------------------------ a file picked on disk

def test_from_file_a_launcher_in_the_folders(installed, folder, env, tmp_path):
    kate = next(a for a in installed if a.id == "org.kde.kate")
    found = apps.from_file(installed, folder / "org.kde.kate.desktop", env)
    assert (found.kind, found.value, found.also, found.name) == (APP, "org.kde.kate", ("kate",), "Kate")
    assert found.app == kate
    # a link to it on the desktop is the same program
    link = tmp_path / "Desktop" / "Editor.desktop"
    link.parent.mkdir()
    link.symlink_to(folder / "org.kde.kate.desktop")
    assert apps.from_file(installed, link, env).app == kate
    assert apps.from_file(installed, str(link), env, seen=["kate"]).value == "kate"


def test_from_file_a_launcher_outside_the_folders(installed, env, tmp_path):
    outside = tmp_path / "Desktop"
    tool = desktop(outside / "My Tool.desktop", {"Name": "A tool", "Name[de]": "Ein Werkzeug"}, Exec="mytool --gui %f")
    found = apps.from_file(installed, tool, env)
    assert (found.kind, found.value, found.also, found.name) == (APP, "my tool", ("mytool",), "A tool")
    assert found.app.path == str(tool) and found.app.id == "My Tool"
    assert apps.from_file(installed, tool, env, language="de").name == "Ein Werkzeug"
    # the name of a program that an installed launcher starts too tells neither apart
    private = desktop(outside / "Private.desktop", Exec="firefox --private-window")
    assert apps.from_file(installed, private, env).also == ()
    # a copy of an installed launcher gives what the installed one gives
    copy = desktop(outside / "org.kde.gwenview.desktop", Name="Gwenview", Exec="gwenview %U")
    assert apps.from_file(installed, copy, env).also == ("gwenview",)
    game = apps.from_file(installed, desktop(outside / "Half-Life.desktop", Exec="steam steam://rungameid/70"), env)
    assert (game.kind, game.value, game.name) == (GAME, "70", "Half-Life")
    for_wine = desktop(outside / "Foo.DESKTOP", Exec="wine foo.exe", StartupWMClass="foo.exe")
    wine = apps.from_file(installed, for_wine, env)
    assert (wine.value, wine.also) == ("foo.exe", ("foo",))
    for not_a_program in (desktop(outside / "web.desktop", Type="Link", URL="https://example.org"),
                          desktop(outside / "folder.desktop", Type="Directory")):
        found = apps.from_file(installed, not_a_program, env)
        assert (found.kind, found.reason, found.value) == (NONE, UNKNOWN, "")


@pytest.fixture
def programs(folder, env, tmp_path):
    """Programs in <tmp>, and the launchers that start them."""
    program(tmp_path / "bin/dolphin", ELF)
    desktop(folder / "org.kde.dolphin.desktop", Name="Dolphin", Exec="dolphin %u", StartupWMClass="dolphin")
    program(tmp_path / "opt/chrome/google-chrome")  # the start script, linked from bin as on a real system
    program(tmp_path / "opt/chrome/chrome", ELF)    # the program behind it
    (tmp_path / "opt/chrome/icon.png").write_bytes(b"\x89PNG")
    (tmp_path / "bin/google-chrome-stable").symlink_to(tmp_path / "opt/chrome/google-chrome")
    (tmp_path / "bin/chrome-too").symlink_to(tmp_path / "opt/chrome/google-chrome")
    desktop(folder / "google-chrome.desktop", Name="Google Chrome", StartupWMClass="google-chrome",
            Exec=f"{tmp_path}/bin/google-chrome-stable %U")
    desktop(folder / "chrome-abc-Default.desktop", Name="A web app", StartupWMClass="crx_abc",
            Exec=f"{tmp_path}/opt/chrome/google-chrome --profile-directory=Default --app-id=abc")
    program(tmp_path / "bin/firefox")               # a start script in bin
    program(tmp_path / "lib/firefox/firefox", ELF)  # what it starts
    desktop(folder / "org.mozilla.firefox.desktop", Name="Firefox", Exec="firefox %u")
    program(tmp_path / "bin/office")
    desktop(folder / "office-writer.desktop", Name="Writer", Exec="office --writer %U")
    desktop(folder / "office-calc.desktop", Name="Calc", Exec="office --calc %U")
    program(tmp_path / "bin/konsole", ELF)
    desktop(folder / "org.kde.konsole.desktop", Name="Konsole", Exec="konsole", StartupWMClass="konsole")
    desktop(folder / "top.desktop", Name="Top", Exec="konsole -e top")
    program(tmp_path / "bin/python3", ELF)
    desktop(folder / "org.example.Tool.desktop", Name="Tool", Exec="python3 /opt/tool/main.py")
    program(tmp_path / "bin/unknown-tool", ELF)
    return apps.scan([folder], env)


def answer(found):
    return found.kind, found.app.id if found.app else None, found.value, found.reason


def test_from_file_a_program_a_launcher_starts(programs, env, tmp_path):
    def pick(path):
        return answer(apps.from_file(programs, tmp_path / path, env))

    assert pick("bin/dolphin") == (APP, "org.kde.dolphin", "org.kde.dolphin", "")  # found on PATH
    assert pick("bin/google-chrome-stable") == (APP, "google-chrome", "google-chrome", "")  # by its full path
    assert pick("opt/chrome/google-chrome") == (APP, "google-chrome", "google-chrome", "")  # what the link leads to
    assert pick("bin/chrome-too") == (APP, "google-chrome", "google-chrome", "")  # another link to the same file
    # the program behind a start script has another name than the window; its launcher knows the window's
    assert pick("opt/chrome/chrome") == (APP, "google-chrome", "google-chrome", "")  # beside the launcher's file
    assert pick("opt/chrome/icon.png") == (APP, "google-chrome", "google-chrome", "")
    assert pick("lib/firefox/firefox") == (APP, "org.mozilla.firefox", "org.mozilla.firefox", "")  # by its name
    assert apps.from_file(programs, tmp_path / "bin/dolphin", env).also == ("dolphin",)
    assert apps.from_file(programs, tmp_path / "bin/dolphin", env, seen=["dolphin"]).value == "dolphin"
    # a terminal is itself, not what one launcher runs in it
    assert pick("bin/konsole") == (APP, "org.kde.konsole", "org.kde.konsole", "")
    only_top = [a for a in programs if a.id == "top"]
    assert answer(apps.from_file(only_top, tmp_path / "bin/konsole", env)) == (GUESS, None, "konsole", "")
    # with nothing but web apps in a browser, the browser's file is one of them
    web_app = [a for a in programs if a.id == "chrome-abc-Default"]
    for path in ("opt/chrome/google-chrome", "opt/chrome/chrome"):
        assert answer(apps.from_file(web_app, tmp_path / path, env))[:2] == (APP, "chrome-abc-Default")


def test_from_file_a_shared_folder_tells_nothing(programs, env, tmp_path):
    # bin holds everybody's programs: lying beside Dolphin doesn't make a file Dolphin's
    found = apps.from_file(programs, tmp_path / "bin/unknown-tool", env)
    assert (found.kind, found.value, found.name, found.app) == (GUESS, "unknown-tool", "unknown-tool", None)
    # nor does a folder right in the home folder, where people keep programs of all kinds
    home = Path(env["HOME"])
    program(home / "Applications/mine", ELF)
    program(home / "Applications/Other", ELF)
    desktop(tmp_path / "share/applications/mine.desktop", Name="Mine", Exec=str(home / "Applications/mine"))
    found = apps.scan([tmp_path / "share/applications"], env)
    assert answer(apps.from_file(found, home / "Applications/mine", env)) == (APP, "mine", "mine", "")
    assert answer(apps.from_file(found, home / "Applications/Other", env)) == (GUESS, None, "other", "")


def test_from_file_several_launchers_start_it(programs, env, tmp_path):
    found = apps.from_file(programs, tmp_path / "bin/office", env)
    assert (found.kind, found.value, found.app, found.name) == (CHOOSE, "", None, "office")
    assert [a.name for a in found.candidates] == ["Calc", "Writer"]
    assert apps.pick(found.candidates[1]).value == "office-writer"


def test_from_file_a_runtime_is_refused(programs, env, tmp_path):
    found = apps.from_file(programs, tmp_path / "bin/python3", env)  # though a launcher starts it
    assert (found.kind, found.reason, found.value, found.name, found.candidates) == (NONE, RUNTIME, "", "python3", ())
    (tmp_path / "bin/python").symlink_to(tmp_path / "bin/python3")
    program(tmp_path / "bin/wine64", ELF)
    (tmp_path / "bin/my-wine").symlink_to(tmp_path / "bin/wine64")
    for name in ("python", "wine64", "my-wine"):
        assert answer(apps.from_file(programs, tmp_path / "bin" / name, env)) == (NONE, None, "", RUNTIME)
    # also when a launcher is called after it
    desktop(tmp_path / "share/applications/python3.desktop", Name="Python 3", Exec="python3", Terminal="true")
    found = apps.scan([tmp_path / "share/applications"], env)
    assert "python3" in ids(found)
    assert answer(apps.from_file(found, tmp_path / "bin/python3", env)) == (NONE, None, "", RUNTIME)


def test_from_file_links_to_one_runtime_are_told_apart(folder, env, tmp_path):
    """Every snap's program is a link to snap itself."""
    program(tmp_path / "bin/snap", ELF)
    for name in ("firefox", "chromium", "no-launcher"):
        (tmp_path / "snapbin").mkdir(exist_ok=True)
        (tmp_path / "snapbin" / name).symlink_to(tmp_path / "bin/snap")
    desktop(folder / "firefox_firefox.desktop", Name="Firefox", Exec=f"env HINT=1 {tmp_path}/snapbin/firefox %u")
    desktop(folder / "chromium_chromium.desktop", Name="Chromium", Exec=f"{tmp_path}/snapbin/chromium %U")
    desktop(folder / "org.mozilla.firefox.desktop", Name="Firefox from elsewhere", Exec="firefox %u")
    found = apps.scan([folder], env)

    def pick(path):
        return answer(apps.from_file(found, tmp_path / path, env))

    assert pick("snapbin/firefox") == (APP, "firefox_firefox", "firefox_firefox", "")
    assert pick("snapbin/chromium") == (APP, "chromium_chromium", "chromium_chromium", "")
    assert pick("snapbin/no-launcher") == pick("bin/snap") == (NONE, None, "", RUNTIME)


def test_from_file_a_flatpak_program_by_its_id(folder, env, tmp_path):
    program(tmp_path / "bin/flatpak", ELF)
    desktop(folder / "com.discordapp.Discord.desktop", Name="Discord", StartupWMClass="discord",
            Exec=f"{tmp_path}/bin/flatpak run --command=com.discordapp.Discord com.discordapp.Discord @@u %U @@")
    found = apps.scan([folder], env)
    exported = program(tmp_path / "exports/bin/com.discordapp.Discord")
    result = apps.from_file(found, exported, env)
    assert (result.kind, result.value, result.also) == (APP, "com.discordapp.discord", ("discord",))
    assert result.name == "Discord"
    assert answer(apps.from_file(found, tmp_path / "bin/flatpak", env)) == (NONE, None, "", RUNTIME)


def test_from_file_a_windows_program(programs, env, tmp_path):
    exe = tmp_path / "Games/Some Game/Game Launcher.EXE"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ\x90\x00")  # no execute bit: on a Windows drive it says nothing either way
    found = apps.from_file(programs, exe, env)
    assert (found.kind, found.value, found.also, found.name, found.app) == \
        (WINDOWS, "game launcher.exe", (), "Game Launcher.EXE", None)


def manifest(appid, name, installdir):
    return (f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"installdir"\t\t"{installdir}"\n'
            f'\t"UserConfig"\n\t{{\n\t\t"language"\t\t"german"\n\t}}\n}}\n')


def test_from_file_in_a_steam_library(programs, env, tmp_path):
    library = tmp_path / "SteamLibrary/steamapps"
    (library / "common/Some Game/bin").mkdir(parents=True)
    (library / "appmanifest_7.acf").write_text(manifest(7, "Another Game", "Another"))
    (library / "appmanifest_42.acf").write_text(manifest(42, "Some Game: Deluxe", "Some Game"))
    (library / "appmanifest_99.acf").write_bytes(b"\x00\x01 not a manifest")
    (library / "appmanifest_0x.acf").write_text('"AppState"\n{\n\t"appid"\t\t"x"\n\t"installdir"\t\t"Some Game"\n}\n')
    exe = library / "common/Some Game/bin/game.exe"
    exe.write_bytes(b"MZ")
    native = program(library / "common/Some Game/game.x86_64", ELF)
    for path in (exe, native, library / "common/Some Game/bin/../game.x86_64"):
        found = apps.from_file(programs, path, env)
        assert (found.kind, found.value, found.name, found.app) == (GAME, "42", "Some Game: Deluxe", None)
    # through a link to the library, as ~/.steam/steam is one
    (tmp_path / "steam").symlink_to(tmp_path / "SteamLibrary")
    (tmp_path / "shortcut.exe").symlink_to(exe)
    assert apps.from_file(programs, tmp_path / "steam/steamapps/common/Some Game/bin/game.exe", env).value == "42"
    assert apps.from_file(programs, tmp_path / "shortcut.exe", env).value == "42"
    # a game Steam has no manifest for: only what the file itself says
    (library / "common/Unlisted").mkdir()
    (library / "common/Unlisted/u.exe").write_bytes(b"MZ")
    assert answer(apps.from_file(programs, library / "common/Unlisted/u.exe", env)) == (WINDOWS, None, "u.exe", "")
    # Proton and Steam's runtimes are what games run through
    (library / "appmanifest_2805730.acf").write_text(manifest(2805730, "Proton 9.0", "Proton 9.0"))
    wine = program(library / "common/Proton 9.0/files/bin/wine-preloader", ELF)
    assert answer(apps.from_file(programs, wine, env)) == (NONE, None, "", RUNTIME)
    # a file that isn't inside a game's folder
    (library / "common/readme.exe").write_bytes(b"MZ")
    for path in ("common/readme.exe", "common/Some Game/../readme.exe"):
        assert answer(apps.from_file(programs, library / path, env)) == (WINDOWS, None, "readme.exe", "")


def test_from_file_an_appimage(folder, env, tmp_path):
    home = Path(env["HOME"])
    loose = program(home / "Applications/Tool-1.2-x86_64.AppImage", ELF)
    known = program(home / "Applications/Notes.AppImage", ELF)
    desktop(folder / "appimagekit-notes.desktop", Name="Notes", Exec=f'"{known}" %U', StartupWMClass="notes")
    found = apps.scan([folder], env)
    assert answer(apps.from_file(found, loose, env)) == (NONE, None, "", UNKNOWN)  # not Notes for lying beside it
    assert answer(apps.from_file(found, known, env)) == (APP, "appimagekit-notes", "appimagekit-notes", "")
    assert apps.from_file(found, known, env).also == ("notes",)


def test_from_file_the_rest(programs, env, tmp_path, monkeypatch):
    def pick(path):
        return answer(apps.from_file(programs, path, env))

    assert pick(program(tmp_path / "Games/Native/Game.x86_64", ELF)) == (GUESS, None, "game.x86_64", "")
    assert pick(program(tmp_path / "Games/Native/start.sh")) == (GUESS, None, "start.sh", "")
    notes = tmp_path / "Games/Native/notes.txt"
    notes.write_text("not a program")
    assert pick(notes) == (NONE, None, "", UNKNOWN)
    notes.chmod(0o755)  # as every file is on a Windows drive
    assert pick(notes) == (NONE, None, "", UNKNOWN)
    no_bit = tmp_path / "Games/Native/no-bit"
    no_bit.write_bytes(ELF)
    assert pick(no_bit) == (NONE, None, "", UNKNOWN)
    named_alike = tmp_path / "Games/Native/dolphin"  # a file that isn't a program, called what a program is
    named_alike.write_text("notes about dolphins")
    assert pick(named_alike) == (NONE, None, "", UNKNOWN)
    assert pick(tmp_path / "missing") == pick(tmp_path) == pick(tmp_path / "Games/Native") == (NONE, None, "", UNKNOWN)
    for a_folder in ("Games/Thing.exe", "opt/chrome/locales", "Games/steamapps/common/Game/data"):
        (tmp_path / a_folder).mkdir(parents=True)
        assert pick(tmp_path / a_folder) == (NONE, None, "", UNKNOWN)
    assert apps.from_file([], tmp_path / "bin/dolphin", env).kind == GUESS  # nothing is known to be installed
    # a path as text, and one that isn't whole
    monkeypatch.chdir(tmp_path)
    assert answer(apps.from_file(programs, "bin/dolphin", env))[1] == "org.kde.dolphin"


# ------------------------------------------------------------ the module itself

def test_it_needs_no_qt():
    """It can be read without the window toolkit, and without what watches the desktop."""
    code = ("import sys; import g502hub.apps as a; a.scan([]); a.from_file([], '/nonexistent'); "
            "heavy = {'PySide6', 'asyncio', 'g502hub.context', 'g502hub.gui'} & set(sys.modules); "
            "sys.exit(str(heavy) if heavy else 0)")
    root = Path(__file__).parent.parent
    done = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
