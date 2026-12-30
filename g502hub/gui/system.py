"""Desktop integration: start at login, on-screen popups, and the one-time permission setup."""

import ctypes
import gc
import os
import shlex
import sys
from pathlib import Path

from PySide6.QtCore import SLOT, QCoreApplication, QObject, QProcess, QTimer, Signal, Slot

import g502hub

from .. import settings, udev

UDEV_RULE_PATH = "/etc/udev/rules.d/70-g502-hub.rules"
PACKAGED_RULE_PATH = "/usr/lib/udev/rules.d/70-g502-hub.rules"  # where distro packages put it
# Made from the models in device.py; udev/70-g502-hub.rules is the same text (a test checks it)
UDEV_RULE = udev.rule()

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
AUTOSTART = CONFIG / "autostart" / "g502-hub.desktop"


def launch_command(*args):
    """The command that starts this app, whether installed or run from a checkout."""
    root = Path(g502hub.__file__).resolve().parent.parent
    cmd = [sys.executable, "-m", "g502hub.gui", *args]
    if (root / "pyproject.toml").exists():  # a source checkout, not an installed package
        cmd = ["env", f"PYTHONPATH={root}", *cmd]
    return cmd


def process_running(name, proc="/proc"):
    """Whether a process with this name (its 15-character comm, like `pgrep -x`) runs.

    Reads /proc instead of starting pgrep, which takes several times longer at startup.
    """
    target = name[:15].encode()
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open(f"{proc}/{pid}/comm", "rb") as f:
                if f.read().rstrip(b"\n") == target:
                    return True
        except OSError:  # gone meanwhile
            continue
    return False


# ------------------------------------------------------------ start at login

def give_back_memory():
    """Hand the memory the app has freed back to the system.

    The C library keeps what a program frees, to use it again, and gives little back by itself: after the
    window's pictures have gone that is some 20 MB the app won't need before the window opens again. Only
    glibc has a call for it. With another C library, or if anything at all is in the way, nothing happens.
    """
    gc.collect()  # first what Python still holds in cycles
    try:
        trim = ctypes.CDLL(None).malloc_trim  # the C library the app already runs on; AttributeError without one
        trim.argtypes, trim.restype = (ctypes.c_size_t,), ctypes.c_int
        trim(0)
    except Exception:  # noqa: BLE001 - tidying up must never be what breaks the app
        pass


def autostart_enabled():
    return AUTOSTART.exists()


def set_autostart(on):
    if not on:
        AUTOSTART.unlink(missing_ok=True)
        return
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    exec_line = " ".join(shlex.quote(a) for a in launch_command("--tray"))
    AUTOSTART.write_text(f"""[Desktop Entry]
Type=Application
Name=G502 Hub
Comment=Keeps live lighting and game rules running for your G502
Exec={exec_line}
Icon=g502-hub
Terminal=false
X-GNOME-Autostart-enabled=true
X-KDE-autostart-after=panel
""")


# ------------------------------------------------------------ on-screen popup

def osd_wanted(kind, data=None):
    """Whether a "dpi" or a "profile" change shows the popup: each has its own switch. One that was
    never touched follows the single switch ("osd") that settings files had before there were two."""
    data = settings.load() if data is None else data
    return bool(data.get(f"osd_{kind}", data.get("osd", True)))


def show_osd(text, icon="input-mouse"):
    """Plasma's own volume-style popup; does nothing elsewhere."""
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    msg = QDBusMessage.createMethodCall("org.kde.plasmashell", "/org/kde/osdService",
                                        "org.kde.osdService", "showText")
    msg.setArguments([icon, text])
    return bus.send(msg)


# ------------------------------------------------------------ click a window

PICK_WINDOW_TIMEOUT_MS = 5 * 60 * 1000  # the crosshair stays until a window is clicked: give them time
CANCELLED = "cancelled"
_picking = set()  # the questions that wait for their answer (kept here, or they would be dropped)


class _WindowPick(QObject):
    """One question to KWin. Its answer comes to one of the two slots; done() is called once."""

    def __init__(self, done):
        super().__init__(QCoreApplication.instance())  # the app's: it goes when Qt is done with it, not sooner
        self._done = done
        _picking.add(self)

    @Slot("QVariantMap")
    def answered(self, info):
        if isinstance(info, dict):
            self.finish({str(key): value for key, value in info.items()}, None)
        else:
            self.finish(None, "KWin's answer isn't about a window")

    @Slot("QDBusError", "QDBusMessage")
    def failed(self, error, _message=None):
        name = error.name()
        self.finish(None, CANCELLED if name == "org.kde.KWin.Error.UserCancel" else f"{name}: {error.message()}")

    def finish(self, info, error):
        if self in _picking:
            _picking.discard(self)
            self.deleteLater()
            self._done(info, error)


def pick_window(done, timeout_ms=PICK_WINDOW_TIMEOUT_MS):
    """KWin's own "which window is this?" (KDE Plasma): the pointer becomes a crosshair until a
    window is clicked; Esc cancels.

    Returns at once and raises nothing of its own. done(info, error) is called once, on this
    thread, when the answer is there: info is what KWin says of the window clicked
    ({"resourceClass": …, "desktopFile": …, "caption": …, "pid": …}) and error None; or info is None
    and error is CANCELLED, or why there's no answer (no bus, no KWin, no click in time)."""
    pick = _WindowPick(done)
    try:
        from PySide6.QtDBus import QDBusConnection, QDBusMessage
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return pick.finish(None, "no session bus")
        call = QDBusMessage.createMethodCall("org.kde.KWin", "/KWin", "org.kde.KWin", "queryWindowInfo")
        sent = bus.callWithCallback(call, pick, SLOT("answered(QVariantMap)"),
                                    SLOT("failed(QDBusError,QDBusMessage)"), int(timeout_ms))
    except Exception as e:  # no QtDBus, say
        return pick.finish(None, f"{type(e).__name__}: {e}")
    if not sent:
        return pick.finish(None, "the question couldn't be sent")
    # Qt answers by then, with a timeout at the latest; should it not, the page still hears back
    late = QTimer(pick, singleShot=True, interval=int(timeout_ms) + 5000)
    late.timeout.connect(lambda: pick.finish(None, "no answer"))
    late.start()
    return None


# ------------------------------------------------------------ permissions

def udev_rule_status():
    """"current", "old" (a rule from an earlier version) or "missing"."""
    status = "missing"
    for path in (UDEV_RULE_PATH, PACKAGED_RULE_PATH):
        try:
            if Path(path).read_text() == UDEV_RULE:
                return "current"
        except OSError:
            continue
        status = "old"
    return status


class PermissionFix(QObject):
    """Install the udev rule as root through pkexec (one password prompt)."""

    finished = Signal(bool, str)  # ok, message

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc = None

    def start(self):
        script = (f"cat > {UDEV_RULE_PATH} && chmod 644 {UDEV_RULE_PATH} && udevadm control --reload "
                  "&& udevadm trigger --action=change --subsystem-match=hidraw "
                  "&& udevadm trigger --action=change --sysname-match=uinput")
        self._proc = QProcess(self)
        self._proc.finished.connect(self._done)
        self._proc.errorOccurred.connect(lambda _: self.finished.emit(False, self.tr("pkexec isn't available")))
        self._proc.start("pkexec", ["sh", "-c", script])
        self._proc.write(UDEV_RULE.encode())
        self._proc.closeWriteChannel()

    def _done(self, code, _status):
        if code == 0:
            self.finished.emit(True, self.tr("Access granted. Replug the mouse if it isn't found in a few seconds."))
        elif code in (126, 127):
            self.finished.emit(False, self.tr("The password prompt was cancelled"))
        else:
            err = bytes(self._proc.readAllStandardError()).decode(errors="replace").strip()
            self.finished.emit(False, err or f"Setup failed (exit code {code})")


def session_info():
    """Lines for bug reports."""
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion
    try:
        kernel = os.uname().release
    except AttributeError:
        kernel = "?"
    return [
        f"G502 Hub {g502hub.__version__}",
        f"Python {sys.version.split()[0]}, Qt {qVersion()}, PySide6 {pyside_version}",
        f"Kernel {kernel}",
        f"Desktop {os.environ.get('XDG_CURRENT_DESKTOP', '?')} ({os.environ.get('XDG_SESSION_TYPE', '?')})",
    ]
