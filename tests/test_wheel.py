"""The color wheel: Qt draws it, and it looks as it did when numpy worked out each pixel."""

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from g502hub.gui import theme, widgets  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def numpy_wheel(size, dpr=2):
    """widgets._HueSatWheel._render as it was: every pixel's hue and saturation worked out."""
    n = size * dpr
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    c = (n - 1) / 2
    dx, dy = (x - c) / c, (c - y) / c
    r = np.hypot(dx, dy)
    hue6 = (np.arctan2(dy, dx) / (2 * np.pi) % 1.0) * 6
    k = (np.array([5, 3, 1], np.float32) + hue6[..., None]) % 6
    rgb = 1 - np.clip(r, 0, 1)[..., None] * np.clip(np.minimum(k, 4 - k), 0, 1)
    alpha = np.clip((1 - r) * c + 0.5, 0, 1)[..., None]
    data = (np.concatenate([rgb[..., ::-1] * alpha, alpha], -1) * 255 + 0.5).astype(np.uint8).tobytes()
    image = QImage(data, n, n, n * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
    image.setDevicePixelRatio(dpr)
    return image


@pytest.mark.parametrize("scale", [1, 1.7, 2])
def test_the_wheel_qt_draws_is_the_one_numpy_drew(app, scale):
    """On a screen at 100, 170 and 200 %: the same colors to the eye, and the same smooth rim."""
    wheel = widgets._HueSatWheel()
    n = round(wheel.width() * scale)

    def shown(picture):
        wheel._image = picture
        screen = QImage(n, n, QImage.Format.Format_RGB32)
        screen.setDevicePixelRatio(scale)
        screen.fill(QColor(theme.SURFACE))
        p = QPainter(screen)
        wheel.render(p, QPoint(0, 0), renderFlags=QWidget.RenderFlag.DrawChildren)  # on the card's color
        p.end()
        return np.frombuffer(screen.constBits(), np.uint8).reshape(n, n, 4)[..., :3].astype(int)

    new, old = shown(wheel._render(wheel.width())), shown(numpy_wheel(wheel.width()))
    off = abs(new - old).max(-1)
    y, x = np.mgrid[0:n, 0:n] - (n - 1) / 2
    to_rim = n / 2 - np.hypot(x, y)
    assert off[to_rim > 2].max() <= 3
    rim = off[abs(to_rim) <= 2]  # one pixel, more or less see-through: both smooth it, each in its way
    assert rim.max() <= 26 and rim.mean() < 4
    assert off[to_rim < -2].max() == 0 and tuple(new[0, 0]) == QColor(theme.SURFACE).getRgb()[2::-1]
