"""The installed programs, and what their windows are called.

A rule's "This app is in front" trigger compares the class of the window in front (KWin's
resourceClass, lower case) with the rule's names. People know a program by its name in the app
launcher, or as a file on disk; this module turns either into those names. No Qt, the standard
library only, and nothing is kept between calls.

    apps = scan(language="de")       every program an app launcher shows, sorted by name
    pick(app, seen)                  a Found for one of them: what to put in the rule
    from_file(apps, path)            a Found for a file picked on disk
    for_class(apps, "org.kde.kate")  the App a window class belongs to, or None (its name, its icon)

`seen` is the window classes that were in front lately (RulesEngine.seen_apps): a candidate among
them is proven, and goes first. None of these raises for a file or a folder that is odd, missing or
unreadable. The parts are there too: data_dirs(env), parse_desktop(path), exec_program(line),
is_runtime(name), and is_shared(window class): do other programs' windows have this class too?

What a Found is, by its `kind`:

    APP      a program. value -> Rule.value, also -> Rule.also, name and app: its launcher
    GAME     a Steam game. Make a "game" rule: value is the appid, name the game's name
    WINDOWS  an .exe. value is its file name in lower case: its window's class under plain Wine only
             (a game from Steam, Lutris or Heroic is called something else)
    GUESS    a program no launcher starts. value is its file name, which may not be its class
    CHOOSE   several launchers start this file. candidates are the Apps: pick() the one chosen
    NONE     nothing to put in a rule. reason is RUNTIME (many programs run through this file) or
             UNKNOWN (not a program, or one whose file doesn't say what its window is called)

Which classes a program has (App.classes), lower case and the likeliest first:

1. the launcher's id (its path under applications/, "/" as "-", without ".desktop"): by convention a
   Wayland window says this;
2. one other name: StartupWMClass if the launcher has one, else the name of the program Exec starts
   (an X11 window says one of these), unless that program is a runtime (python, java, wine, sh,
   flatpak…), is given something to run or open (konsole -e …, gjs main.js, a web address: the
   window then has that thing's name, or one other programs' windows have too) or is started by
   several launchers.

A launcher for Wine has StartupWMClass first: Wine writes the exe's name there, and the id is only
a folder path. A launcher that starts a Steam game (steam://rungameid/N) has steam_appid set and
is a game, not an app; its one class is what Proton calls its window. For a non-Steam game added
to Steam, N is a 64-bit number with the shortcut's id in its top half: steam_appid is that id, as
context.py reports the running game, steam_shortcut is set, and it has no class (its window isn't
called by that id).

An App with `terminal` set runs inside a terminal window, so its window has the terminal's class:
no rule for it can match by class.
"""

import os
import re
import shlex
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path

APP, GAME, WINDOWS, GUESS, CHOOSE, NONE = "app", "game", "windows", "guess", "choose", "none"
RUNTIME, UNKNOWN = "runtime", "unknown"

# Programs that run other programs: their name says nothing about the window (versions are cut
# off before looking here: python3.14, python3.14t, wine64, qdbus6)
RUNTIMES = {
    "env", "sh", "bash", "dash", "zsh", "fish", "ksh", "python", "pythonw", "pypy", "perl", "ruby", "node",
    "nodejs", "php",
    "lua", "luajit", "java", "javaws", "mono", "dotnet", "electron", "wine", "wine-stable", "wine-staging",
    "wine-development", "wine-devel", "wineconsole", "proton", "flatpak", "snap", "steam-runtime", "steam-run",
    "xdg-open", "gtk-launch", "gio", "exo-open", "kioclient", "kde-open", "kstart", "gamemoderun", "mangohud",
    "gamescope", "prime-run", "pkexec", "sudo", "kdesu", "su-to-root", "systemd-run", "dbus-launch",
    "dbus-run-session", "nohup", "nice", "ionice", "setsid", "bottles-cli", "umu-run", "appimagelauncher",
    "x-terminal-emulator", "qdbus", "busctl", "plasma-open-settings", "kcmshell", "toolbox", "distrobox",
    "distrobox-enter", "podman", "docker", "bwrap", "firejail",
}
# Programs that are themselves, unless they are given something else to open or run
WRAPPERS = {"konsole", "xterm", "gnome-terminal", "kgx", "ptyxis", "alacritty", "kitty", "foot", "wezterm",
            "xfce4-terminal", "tilix", "terminator", "systemsettings", "steam", "lutris", "heroic"}
# Window classes that games share: Valve's Wine calls a game's window steam_app_<SteamAppId>, or
# steam_proton without one, and launchers that start games outside Steam set that id to "default"
# or 0 (read in Valve's Wine and in umu-launcher; not seen on a window here)
SHARED_CLASSES = {"steam_app_default", "steam_app_0", "steam_proton"}
# Folders where unrelated programs lie side by side, whatever leads to them
SHARED_FOLDERS = {"bin", "sbin", "games", "libexec", "lib", "lib64", "lib32", "share"}

MAX_DEPTH = 6        # folders below applications/ (Wine writes wine/Programs/<maker>/<program>.desktop)
MAX_ENTRIES = 20000  # files and folders looked at in one applications folder
MAX_BYTES = 1 << 20  # read of one file (a launcher is a few kilobytes, with every language a few hundred)
MAX_EXEC = 8192      # characters of an Exec line that are looked at

_FIELD_CODE = re.compile(r"%[a-zA-Z]")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_STEAM_GAME = re.compile(r"steam://rungameid/([0-9]{1,20})(?![0-9])")  # as many digits as 64 bits have
_THREADS = re.compile(r"(?<=[0-9])t$")
_ESCAPES = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


@dataclass(frozen=True)
class App:
    """A program, as an app launcher shows it."""
    id: str                  # the launcher's id: its path under applications/, "/" as "-", no ".desktop"
    name: str                # in the language asked for
    generic: str = ""        # what kind of program it is ("Web Browser"), for searching
    icon: str = ""           # the name of an icon in the theme, or the path of a picture
    program: str = ""        # the program Exec starts (its file name); "" for a runtime or a wrapper
    classes: tuple = ()      # the window classes to expect, lower case, the likeliest first
    path: str = ""           # the .desktop file
    wmclass: str = ""        # StartupWMClass, as written
    command: str = ""        # what Exec runs, as written: a path, or a name to find on PATH
    steam_appid: str = ""    # for a launcher that starts a Steam game: it's a game, not an app
    terminal: bool = False   # it runs in a terminal window, and its window has the terminal's class
    steam_shortcut: bool = False  # steam_appid is the id of a non-Steam game's shortcut in Steam


@dataclass(frozen=True)
class Found:
    """What a chosen program or file gives a rule (see the kinds at the top)."""
    kind: str
    value: str = ""
    also: tuple = ()
    name: str = ""           # what to call it: the program's or the game's name, else the file's
    app: App | None = None
    candidates: tuple = ()
    reason: str = ""


# ------------------------------------------------------------ reading launchers

def data_dirs(env=None):
    """Every folder of launchers, the one that wins first: the user's own, the system's, then where
    Flatpak and snap put theirs (the session lists those, but an app started outside it has no list)."""
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home())
    data_home = env.get("XDG_DATA_HOME") or ""
    data_home = Path(data_home) if data_home.startswith("/") else home / ".local/share"
    shares = [data_home]
    shares += [Path(p) for p in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
               if p.startswith("/")]
    shares += [data_home / "flatpak/exports/share", Path("/var/lib/flatpak/exports/share"),
               Path("/var/lib/snapd/desktop")]
    out, seen = [], set()
    for share in shares:
        folder = share / "applications"
        real = os.path.realpath(folder)
        if real not in seen:
            seen.add(real)
            out.append(folder)
    return out


def _read(path):
    """A file's text, or "" for one that is missing, unreadable, binary, or not a plain file (a pipe
    would never finish)."""
    try:
        if not os.path.isfile(path):
            return ""
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES)
    except OSError:
        return ""
    return "" if b"\0" in data else data.decode("utf-8-sig", errors="replace")


def parse_desktop(path):
    """A launcher's [Desktop Entry] group as {key: value}, the keys with their [language].
    {} for a file that isn't a launcher: missing, unreadable, empty, binary, without that group."""
    entry, inside = {}, False
    for line in _read(path).splitlines():
        line = line.strip()
        if not line or line[0] == "#":
            continue
        if line[0] == "[":
            if inside:
                break  # its actions follow, each a group of its own
            inside = line == "[Desktop Entry]"
        elif inside:
            key, sep, value = line.partition("=")
            if sep:
                entry.setdefault(key.rstrip(), value.lstrip())
    return entry


def _unescape(value):
    """A launcher's text as it reads (\\s, \\n, \\t, \\r and \\\\ are its escapes)."""
    if "\\" not in value:
        return value
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(0)), value)


def _flag(entry, key):
    return entry.get(key, "").lower() == "true"


def _languages(language):
    """The [language] keys to look for, the closest first: "de_DE.UTF-8" gives de_DE, de."""
    out = []
    for lang in (language or "").replace("-", "_").split(":"):
        lang, _, modifier = lang.partition("@")
        base, _, country = lang.split(".")[0].partition("_")
        if not base:
            continue
        keys = [f"{base}_{country}@{modifier}" if country and modifier else "",
                f"{base}_{country}" if country else "", f"{base}@{modifier}" if modifier else "", base]
        out += [k for k in keys if k and k not in out]
    return out


def _localized(entry, key, languages):
    for lang in languages:
        value = entry.get(f"{key}[{lang}]")
        if value:
            break
    else:
        value = entry.get(key, "")
    return " ".join(_unescape(value).split())


def split_exec(line):
    """An Exec line's arguments, without its field codes (%f, %U…)."""
    line = _unescape(line[:MAX_EXEC]).replace("\0", "").replace("%%", "\0")
    try:
        args = shlex.split(line)
    except ValueError:  # a quote left open
        args = line.split()
    args = [_FIELD_CODE.sub("", arg).replace("\0", "%") for arg in args]
    return [arg for arg in args if arg]


def is_runtime(name):
    """Is this a program others run through (python3.14, java, wine64, sh, flatpak…)?"""
    name = os.path.basename(name).lower()
    bare = _THREADS.sub("", name)  # python3.14t: the build without the lock is as much Python
    return name in RUNTIMES or bare.rstrip("0123456789.").rstrip("-_") in RUNTIMES


def is_shared(window_class):
    """Do other programs' windows have this class too? A program without a window name of its own
    gets the name of what runs it (python3, electron, java), and some games get one for all
    (SHARED_CLASSES). A rule for such a class is on for all of them."""
    if not isinstance(window_class, str):
        return False
    name = window_class.strip().lower()
    return name in SHARED_CLASSES or ("/" not in name and is_runtime(name))


def _is_wine(name):
    return is_runtime(name) and os.path.basename(name).lower().startswith("wine")


def _own_name(command, alone=True):
    """The name a program's window may have: the file's, unless it only runs something else."""
    name = os.path.basename(command)
    if not name or is_runtime(name) or name.lower().endswith(".appimage"):
        return ""
    if name.lower() in WRAPPERS and not alone:
        return ""
    return name


def _steam_id(args):
    """(appid, is it a shortcut's) of the Steam game an Exec line starts, the id as context.py
    reports that game running; ("", False) when it starts none. The shortcut Steam writes for a
    non-Steam game names a 64-bit number, with the shortcut's id in the top half."""
    game = _STEAM_GAME.search(" ".join(args))
    number = int(game.group(1)) if game else 0
    if not 0 < number < 1 << 64:
        return "", False
    if number >= 1 << 32:
        return str(number >> 32), True
    return str(number), False


def exec_program(line):
    """(command, program, Steam appid) of an Exec line.

    command is the file it runs, as written. program is the name its window may have: that file's
    name, or "" when the file runs or opens something else (a runtime, an AppImage, a browser given
    a web app, any program given more than options: a terminal a command, gjs a script, a browser
    an address). The appid is set when it starts a Steam game."""
    return _exec(line)[:3]


def _exec(line):
    """exec_program's three, and whether the appid is that of a non-Steam game's shortcut."""
    args = split_exec(line)
    while args and os.path.basename(args[0]) == "env":  # env VAR=value … program
        args = args[1:]
        while args and (args[0].startswith("-") or _ASSIGNMENT.match(args[0])):
            args = args[2 if args[0] in ("-u", "--unset", "-C", "--chdir") else 1:]
    if not args:
        return "", "", "", False
    command = args[0]
    appid, shortcut = _steam_id(args)
    if appid:
        return command, "", appid, shortcut
    if os.path.basename(command) == "flatpak" and "run" in args:
        inner = ""
        for i, arg in enumerate(args):
            if arg.startswith("--command="):
                inner = arg.partition("=")[2]
            elif arg == "--command" and i + 1 < len(args):
                inner = args[i + 1]
        return command, _own_name(inner), "", False
    if any(arg.startswith(("--app-id=", "--app=")) for arg in args):  # a web app in a browser's window
        return command, "", "", False
    # Given something to run or open (no list of runtimes knows every helper: gjs, qml6, xvfb-run…):
    # the program's name is then what many windows are called, or not this one. A rule that also
    # looked for it would come on for other programs.
    if any(not arg.startswith("-") for arg in args[1:]):
        return command, "", "", False
    return command, _own_name(command, alone=len(args) == 1), "", False


def _is_program(path):
    """Can this file be run? Its first bytes say so, with the execute bit (which every file has on
    a Windows drive)."""
    try:
        if not os.access(path, os.X_OK):
            return False
        with open(path, "rb") as f:
            start = f.read(4)
    except OSError:
        return False
    return start == b"\x7fELF" or start[:2] == b"#!"


def _which(command, env):
    """The file a command names: itself if it's a path, else the first one of that name on PATH."""
    def runs(path):
        return os.path.isfile(path) and os.access(path, os.X_OK)

    if os.path.isabs(command):
        return command if runs(command) else None
    if not command or "/" in command:
        return None
    for folder in (env.get("PATH") or os.defpath).split(os.pathsep):
        if folder and runs(os.path.join(folder, command)):
            return os.path.join(folder, command)
    return None


def _launchers(top):
    """(id, path) of every .desktop file below an applications folder. Each folder once (a link
    back up the tree never ends), not too deep, and not more than MAX_ENTRIES files and folders."""
    left, seen, stack = MAX_ENTRIES, set(), [(os.fspath(top), "", 0)]
    while stack and left > 0:
        folder, prefix, depth = stack.pop()
        real = os.path.realpath(folder)
        if real in seen:
            continue
        seen.add(real)
        try:
            with os.scandir(folder) as it:
                entries = sorted(islice(it, left), key=lambda e: e.name)
        except OSError:
            continue
        left -= len(entries)
        below = []
        for e in entries:
            try:
                if e.is_dir():
                    if depth < MAX_DEPTH:
                        below.append((e.path, f"{prefix}{e.name}-", depth + 1))
                elif e.name.endswith(".desktop") and e.name != ".desktop" and e.is_file():
                    yield prefix + e.name[:-len(".desktop")], e.path
            except OSError:
                continue
        stack.extend(reversed(below))


def _shown(entry, desktops):
    """Would an app launcher on this desktop list the entry?"""
    if entry.get("Type") != "Application" or _flag(entry, "NoDisplay") or _flag(entry, "Hidden"):
        return False
    if not desktops:  # nobody said which desktop this is: hide nothing for its sake
        return True
    only = {d for d in entry.get("OnlyShowIn", "").split(";") if d}
    never = {d for d in entry.get("NotShowIn", "").split(";") if d}
    return not (only and not only & desktops) and not never & desktops


def _app(entry, app_id, path, languages):
    command, program, appid, shortcut = _exec(entry.get("Exec", ""))
    return App(id=app_id, name=_localized(entry, "Name", languages) or app_id,
               generic=_localized(entry, "GenericName", languages), icon=_unescape(entry.get("Icon", "")),
               program=program, path=os.fspath(path), wmclass=_unescape(entry.get("StartupWMClass", "")).strip(),
               command=command, steam_appid=appid, terminal=_flag(entry, "Terminal"), steam_shortcut=shortcut)


def _classes(app, shared=()):
    """The window classes to expect of a program (the rules are at the top). shared: the program
    names that several launchers start."""
    if app.steam_appid:
        return () if app.steam_shortcut else (f"steam_app_{app.steam_appid}",)
    first, program = app.id.lower(), app.program.lower()
    other = app.wmclass.lower() or ("" if program in shared else program)
    for_wine = app.wmclass and (_is_wine(app.command) or first.startswith("wine-"))
    names = (other, first) if for_wine else (first, other)
    return tuple(dict.fromkeys(n for n in names if n))


def scan(dirs=None, env=None, language=None):
    """Every program an app launcher would show, sorted by name.

    dirs: the applications folders, the one that wins first (data_dirs(env) if None); a launcher in
    an earlier folder hides those of the same id in later ones, also when it says Hidden=true.
    env: for XDG_CURRENT_DESKTOP (OnlyShowIn, NotShowIn) and PATH (TryExec); os.environ if None.
    language: for the names, "de", "pt_BR" or "de_DE.UTF-8"; the environment's if None."""
    env = os.environ if env is None else env
    if language is None:
        language = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or ""
    languages = _languages(language)
    desktops = {d for d in (env.get("XDG_CURRENT_DESKTOP") or "").split(":") if d}
    taken, found = set(), []
    for top in data_dirs(env) if dirs is None else dirs:
        for app_id, path in _launchers(top):
            if app_id in taken:
                continue
            taken.add(app_id)
            entry = parse_desktop(path)
            if not _shown(entry, desktops):
                continue
            wanted = _unescape(entry.get("TryExec", "")).strip()
            if wanted and not _which(wanted, env):
                continue  # the launcher is left over from a program that is gone
            found.append(_app(entry, app_id, path, languages))
    starts = {}
    for app in found:
        if app.program:
            starts[app.program.lower()] = starts.get(app.program.lower(), 0) + 1
    shared = {program for program, n in starts.items() if n > 1}
    return sorted((replace(app, classes=_classes(app, shared)) for app in found),
                  key=lambda app: (app.name.casefold(), app.id))


# ------------------------------------------------------------ what a rule needs

def for_class(apps, window_class):
    """The program a window class belongs to, or None: the one whose id it is, else one that names
    it as StartupWMClass, else the only one whose program is called that."""
    want = (window_class or "").strip().lower()
    if not want:
        return None
    for app in apps:
        if app.id.lower() == want:
            return app
    for app in apps:
        if app.wmclass.lower() == want or (app.steam_appid and want in app.classes):
            return app
    by_program = [app for app in apps if app.program.lower() == want]
    return by_program[0] if len(by_program) == 1 else None


def pick(app, seen=()):
    """What choosing a program gives a rule: APP with its classes, the first as the value, or GAME
    for a Steam game's launcher. A class that was in front lately (seen) goes first."""
    if app.steam_appid:
        return Found(GAME, app.steam_appid, name=app.name, app=app)
    lately = {s.lower() for s in seen if isinstance(s, str)}
    names = sorted(app.classes, key=lambda c: c not in lately)
    if not names:
        return Found(NONE, name=app.name, app=app, reason=UNKNOWN)
    return Found(APP, names[0], tuple(names[1:]), app.name, app)


def from_file(apps, path, env=None, seen=(), language=None):
    """What a file picked on disk gives a rule (see the kinds at the top).

    A .desktop file is its program. A file in a Steam library is that game. An .exe is a Windows
    program. Any other file is looked up in the launchers (apps, from scan): the ones that start
    this very file, else the ones whose program lies in the same folder (unless it's a folder
    programs share, like /usr/bin), else the ones whose program has the same name. One launcher is
    the answer, several are given to choose from. A runtime is refused; a program no launcher knows
    is a guess by its name; an AppImage no launcher knows, or a file that isn't a program, is nothing.

    env: for PATH and HOME; seen: as for pick(); language: for the name of a launcher outside the
    folders scan() read."""
    env = os.environ if env is None else env
    path = os.path.abspath(os.fspath(path))
    name = os.path.basename(path)
    low = name.lower()
    nothing = Found(NONE, name=name, reason=UNKNOWN)
    if not os.path.isfile(path):
        return nothing
    real = os.path.realpath(path)
    if low.endswith(".desktop"):
        app = next((a for a in apps if os.path.realpath(a.path) == real), None) \
            or _lone_launcher(apps, path, language)
        return pick(app, seen) if app else nothing
    game = _steam_game(path) or (_steam_game(real) if real != path else None)
    if game:
        return game
    if low.endswith(".exe"):
        return Found(WINDOWS, low, name=name)
    if is_runtime(name):
        return Found(NONE, name=name, reason=RUNTIME)
    runs = _is_program(path)
    starters = _starters(apps, path, real, env, runs)
    if len(starters) == 1:
        return pick(starters[0], seen)
    if starters:
        return Found(CHOOSE, name=name, candidates=tuple(starters))
    if is_runtime(real):  # a link to one, under a name no launcher starts
        return Found(NONE, name=name, reason=RUNTIME)
    if low.endswith(".appimage") or not runs:  # what is inside an AppImage names the window, not the file
        return nothing
    return Found(GUESS, low, name=name)


def _lone_launcher(apps, path, language):
    """The App of a launcher that lies outside the folders scan() read, by itself; None if it isn't one."""
    entry = parse_desktop(path)
    if entry.get("Type") != "Application":
        return None
    app = _app(entry, os.path.basename(path)[:-len(".desktop")], path, _languages(language))
    others = {a.program.lower() for a in apps if a.program and a.id != app.id}
    return replace(app, classes=_classes(app, others))


def _steam_game(path):
    """A Found for a file inside a Steam library (…/steamapps/common/<folder>/…), from the game's
    manifest beside that folder; None for any other file."""
    parts = Path(path).parts
    at = next((i for i in range(len(parts) - 3)
               if parts[i].lower() == "steamapps" and parts[i + 1].lower() == "common"), None)
    if at is None:
        return None
    from .context import is_tool, parse_vdf  # here, as nothing else in this module needs it
    folder = parts[at + 2].lower()
    try:
        manifests = sorted(islice(Path(*parts[:at + 1]).glob("appmanifest_*.acf"), MAX_ENTRIES))
    except OSError:
        return None
    for manifest in manifests:
        state = parse_vdf(_read(manifest)).get("AppState")
        if not isinstance(state, dict):
            continue
        appid, installed, name = (state.get(k) for k in ("appid", "installdir", "name"))
        if not isinstance(installed, str) or installed.lower() != folder:
            continue
        if not isinstance(appid, str) or not appid.isdecimal():
            continue
        name = name if isinstance(name, str) and name else parts[at + 2]
        if is_tool(int(appid), name):  # Proton, a Steam runtime: games run through it
            return Found(NONE, name=name, reason=RUNTIME)
        return Found(GAME, str(int(appid)), name=name)
    return None


def _shared_folder(folder, env):
    """Is this a folder where unrelated programs lie side by side (/usr/bin, ~/Applications…)?"""
    home = os.path.realpath(env.get("HOME") or Path.home())
    on_path = {os.path.realpath(d) for d in (env.get("PATH") or os.defpath).split(os.pathsep) if d}
    parent = os.path.dirname(folder)
    return (folder in on_path or os.path.basename(folder) in SHARED_FOLDERS or folder in ("/", home)
            or parent in ("/", home))


def _itself(launchers):
    """Those that start the program as itself, before those that start something in it (a web app
    in a browser); all of them if none does."""
    return [app for app in launchers if app.program] or launchers


def _spot(path):
    """Where a file lies, the folders on the way followed but not the file itself, should it be a link."""
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def _starters(apps, path, real, env, runs):
    """The launchers that start a file (how is told at from_file). runs: the file is a program."""
    targets = []
    for app in apps:
        target = None if is_runtime(app.command) else _which(app.command, env)
        if target:
            targets.append((app, target))
    # by where it lies, or by what it leads to; but /snap/bin/firefox leads to snap, as every snap's program does
    through_runtime, spot = is_runtime(real), _spot(path)
    same = [app for app, target in targets
            if _spot(target) == spot or (not through_runtime and os.path.realpath(target) == real)]
    # not the launchers that only use it to run something else (konsole -e top, steam steam://…)
    same = [app for app in same if app.program or os.path.basename(app.command).lower() not in WRAPPERS]
    if same:
        return _itself(same)
    folder = os.path.dirname(real)
    if not path.lower().endswith(".appimage") and not _shared_folder(folder, env):
        beside = [app for app, target in targets if not target.lower().endswith(".appimage")
                  and folder in (os.path.dirname(os.path.realpath(target)),
                                 os.path.realpath(os.path.dirname(target)))]
        if beside:
            return _itself(beside)
    if not runs:
        return []
    names = {os.path.basename(path).lower()} | (set() if through_runtime else {os.path.basename(real).lower()})
    return [app for app in apps
            if not app.steam_appid and (app.program.lower() in names or app.id.lower() in names)]
