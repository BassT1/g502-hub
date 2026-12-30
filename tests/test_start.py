"""What the app takes when it starts, in a process of its own: it waits in the tray for days with it."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from g502hub.gui import photo  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def run(script, *args, home=None):
    """What `script` prints, in a Python of its own."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    for name in ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY"):  # nothing of the real desktop
        env.pop(name, None)
    if home is not None:
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"))
    done = subprocess.run([sys.executable, "-c", script, *args], cwd=ROOT, capture_output=True, text=True,
                          timeout=120, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stdout.strip()


def test_the_app_starts_without_numpy():
    """It takes some 40 ms and 10 MB and starts a dozen threads: for the picture maths of live effects
    and a photo with lights in it, not for an app waiting in the tray."""
    out = run("import sys, g502hub.gui.app, g502hub.cli; print('numpy' in sys.modules)")
    assert out == "False"


def test_a_photo_without_lights_is_shown_as_it_is_without_numpy(app, monkeypatch):
    w, h = photo.X_PHOTO.size
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(QColor(40, 90, 200, 255))
    image.setPixelColor(7, 9, QColor(250, 10, 10, 128))
    monkeypatch.setitem(sys.modules, "numpy", None)  # importing it now would fail
    skin = photo.PhotoSkin(image, photo.X_PHOTO)
    assert skin.ready and skin.masks == {} and skin.base == image and skin.base is not image


# The app as main() makes it for `--tray`: the whole window, which waits unseen. A simulated mouse, the
# settings and pictures of a made-up home, and nothing of the desktop.
WINDOW = """
import json, os, sys, time
sys.path.insert(0, "tests")
from test_device import MemoryG502
from g502hub import backup, context, device, keylabels
from g502hub.gui import app as app_mod, photo, state, system, theme, updates
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

MODEL = next(m for m in device.ALL_MODELS if m.slug == sys.argv[1])

class Mouse(MemoryG502):
    def __init__(self, *args, **kwargs):
        dump = json.load(open("tests/fixtures/onboard-c08b.json"))
        super().__init__({"current_profile": 1, **dump})
        self.product_id, self.path = MODEL.cable[0], None
    def firmware(self): return []
    def name(self): return MODEL.name
    def dpi_ranges(self, sensor=0): return [(100, 25600, 50)]
    def report_intervals(self): return [1, 2, 4, 8]
    def led_zones(self):
        effects = {0x00: 0, 0x01: 1, 0x03: 2, 0x0A: 3}
        return [device.LedZone(0, 1, effects), device.LedZone(1, 2, effects)]
    def set_led(self, *args, **kwargs): pass
    def set_dpi(self, *args, **kwargs): pass

state.G502 = Mouse
backup.save = lambda *args, **kwargs: None
context.ContextWatcher.start = context.ContextWatcher.stop = lambda self: None
keylabels.current_layout = lambda: ("us", "")
system.process_running = lambda name: False
updates.Updates.check_if_due = lambda self: None

app = app_mod.QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(theme.STYLESHEET)

def tell(*facts):
    print(json.dumps(facts), flush=True)
    os._exit(0)  # not through the window's shutdown, which isn't what is tested

def wait_for(what):
    end = time.monotonic() + 20
    while not what() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
    assert what()

picture = photo.PHOTOS[MODEL.photo]  # a grey mouse, its lights lit in blue as on Logitech's photo
drawn = QImage(*picture.size, QImage.Format.Format_ARGB32)
drawn.fill(QColor(90, 90, 95))
p = QPainter(drawn)
for rect, _, _ in picture.leds.values():
    p.fillRect(rect, QColor(20, 120, 255))
p.end()
picture.path.parent.mkdir(parents=True, exist_ok=True)
assert drawn.save(str(picture.path))

window = app_mod.MainWindow()
wait_for(lambda: window.state.connected and window.view.skin.ready)
assert window.state.model == MODEL.name and window.view.skin.photo is picture and not window.live.active
"""


def test_waiting_in_the_tray_takes_no_numpy_whatever_the_picture(tmp_path):
    """The HERO's picture has lights in it. They're split off it when the window opens, and look as before."""
    out = run(WINDOW + """
in_the_tray = "numpy" in sys.modules
window.view.set_live({0: QColor("red"), 1: QColor("red")})  # nothing a hidden picture is told needs them
app.processEvents()
in_the_tray = in_the_tray or "numpy" in sys.modules
window.show()
wait_for(window.view.isVisible)

def lights():
    shown = window.view.grab().toImage()
    middle = [window.view._transform().map(QRectF(rect).center()) for rect, _, _ in picture.leds.values()]
    dpr = shown.devicePixelRatio()
    return [shown.pixelColor(round(at.x() * dpr), round(at.y() * dpr)).getRgb()[:3] for at in middle]

red = lights()
window.view.set_live({0: QColor("black"), 1: QColor("black")})
tell(in_the_tray, "numpy" in sys.modules, red, lights())
""", "g502-hero", home=tmp_path)
    in_the_tray, opened, red, off = json.loads(out)
    assert not in_the_tray and opened
    assert len(red) == len(off) == 2
    for r, g, b in red:
        assert r > 150 and g < 90 and b < 90
    for r, g, b in off:  # dark plastic, not the blue of the photo
        assert max(r, g, b) < 110 and b - r < 30


def test_no_page_takes_numpy_while_live_lighting_is_off(tmp_path):
    """On a mouse whose picture has no lights in it, nothing at all does: not the color wheel either."""
    out = run(WINDOW + """
from g502hub.gui import widgets
window.show()
for page in app_mod.RAIL:
    window.open_page(page)
    app.processEvents()
    window.grab()  # painted, too
tell("numpy" in sys.modules, None not in window.pages, len(window.findChildren(widgets._HueSatWheel)))
""", "g502-x-plus", home=tmp_path)
    numpy, every_page, wheels = json.loads(out)
    assert not numpy and every_page and wheels


@pytest.mark.parametrize("effect", [
    # a cover's colors, a picture of the screen, sound
    "cover = QImage(64, 64, QImage.Format.Format_RGB32); cover.fill(QColor('red')); done = live.art_palette(cover)[1]",
    "from g502hub.effects import screen; done = lightfx.sample(screen.rgb_from_buffer(bytes([255, 0, 0] * 64), 8, 8, 24))",
    "from g502hub.effects import audio; import numpy; done = [audio.Analyzer().feed(numpy.ones(4096)).level > 0.9, 0, 0]",
])
def test_an_effect_that_needs_numpy_gets_it(effect):
    """The first one to start in an app that has done without it."""
    out = run("import json, sys\nfrom PySide6.QtGui import QColor, QImage\nfrom g502hub import lightfx\n"
              f"from g502hub.gui import live\nbefore = 'numpy' in sys.modules\n{effect}\n"
              "print(json.dumps([before, 'numpy' in sys.modules, [float(c) for c in done]]))")
    before, after, color = json.loads(out)
    assert not before and after and color == pytest.approx([1, 0, 0], abs=0.02)
