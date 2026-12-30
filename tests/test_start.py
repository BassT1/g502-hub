"""What the app takes when it starts, in a process of its own: it waits in the tray for days with it."""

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


def run(script):
    """What `script` prints, in a Python of its own."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    for name in ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY"):  # nothing of the real desktop
        env.pop(name, None)
    done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stdout.strip()


def test_the_app_starts_without_numpy():
    """It takes some 40 ms and 10 MB and starts a dozen threads: for the picture maths of live effects, the
    color wheel and a photo with lights in it, not for an app waiting in the tray."""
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
