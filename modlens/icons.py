"""ModLens icon set: simple line icons drawn in code (no image files).

Every icon is drawn on a 24x24 grid with a 2px rounded stroke, so the
set stays consistent and scales cleanly on high-DPI screens.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

# Energy Tracks brand colours
CHARCOAL = "#403F3D"
GREEN = "#4FA276"
GREEN_DARK = "#2F7A52"
ACCENT = CHARCOAL     # project / windows
LINK = GREEN          # connection
POLL = GREEN_DARK     # polling
BAC = GREEN           # BACnet
DANGER = "#C0392B"


def _paint(draw, color: str, size: int = 48) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 24, size / 24)
    pen = QPen(QColor(color), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    draw(p, QColor(color))
    p.end()
    return pm


def _new(p, c):
    p.drawRoundedRect(QRectF(3, 4, 18, 16), 2.5, 2.5)
    p.drawLine(3, 8.5, 21, 8.5)
    p.drawLine(12, 11.5, 12, 17.5)
    p.drawLine(9, 14.5, 15, 14.5)


def _open(p, c):
    path = QPainterPath(QPointF(3, 18))
    path.lineTo(3, 6); path.lineTo(9, 6); path.lineTo(11, 8); path.lineTo(19, 8); path.lineTo(19, 10)
    p.drawPath(path)
    path = QPainterPath(QPointF(3, 18))
    path.lineTo(6, 10.5); path.lineTo(22, 10.5); path.lineTo(19, 18); path.closeSubpath()
    p.drawPath(path)


def _save(p, c):
    p.drawRoundedRect(QRectF(4, 4, 16, 16), 2, 2)
    p.drawRect(QRectF(8, 4, 8, 5))
    p.drawRoundedRect(QRectF(7.5, 13, 9, 7), 1, 1)


def _connect(p, c):
    # plug and socket joined
    p.drawLine(2, 12, 6, 12)
    p.drawRoundedRect(QRectF(6, 8, 5, 8), 1.5, 1.5)
    p.drawLine(11, 10, 13, 10); p.drawLine(11, 14, 13, 14)
    p.drawRoundedRect(QRectF(13, 8, 5, 8), 1.5, 1.5)
    p.drawLine(18, 12, 22, 12)


def _disconnect(p, c):
    p.drawLine(2, 12, 5, 12)
    p.drawRoundedRect(QRectF(5, 8, 5, 8), 1.5, 1.5)
    p.drawLine(10, 10, 11.5, 10); p.drawLine(10, 14, 11.5, 14)
    p.drawRoundedRect(QRectF(14, 8, 5, 8), 1.5, 1.5)
    p.drawLine(19, 12, 22, 12)
    p.drawLine(12.5, 4, 11, 7); p.drawLine(12.5, 20, 11, 17)


def _setup(p, c):
    # sliders
    for y, x in ((6, 15), (12, 8), (18, 13)):
        p.drawLine(3, y, 21, y)
        p.save(); p.setBrush(QColor("#ffffff")); p.drawEllipse(QPointF(x, y), 2.4, 2.4); p.restore()


def _read(p, c):
    path = QPainterPath()
    path.arcMoveTo(QRectF(4, 4, 16, 16), 60)
    path.arcTo(QRectF(4, 4, 16, 16), 60, 300)
    p.drawPath(path)
    p.drawLine(QPointF(16, 3.5), QPointF(16.3, 7.4)); p.drawLine(QPointF(16.3, 7.4), QPointF(12.4, 7.8))


def _pause(p, c):
    p.drawEllipse(QRectF(3, 3, 18, 18))
    p.drawLine(10, 9, 10, 15); p.drawLine(14, 9, 14, 15)


def _bacnet(p, c):
    # three linked building nodes
    p.drawRoundedRect(QRectF(9, 2.5, 6, 5), 1.2, 1.2)
    p.drawRoundedRect(QRectF(2.5, 16.5, 6, 5), 1.2, 1.2)
    p.drawRoundedRect(QRectF(15.5, 16.5, 6, 5), 1.2, 1.2)
    p.drawLine(12, 7.5, 12, 12)
    p.drawLine(5.5, 12, 18.5, 12)
    p.drawLine(5.5, 12, 5.5, 16.5); p.drawLine(18.5, 12, 18.5, 16.5)


def _tile(p, c):
    for x, y in ((3.5, 3.5), (13, 3.5), (3.5, 13), (13, 13)):
        p.drawRoundedRect(QRectF(x, y, 7.5, 7.5), 1.5, 1.5)


def _tabs(p, c):
    p.drawRoundedRect(QRectF(3, 7, 18, 13), 2, 2)
    p.drawLine(QPointF(3, 7), QPointF(3, 5)); p.drawLine(QPointF(3, 5), QPointF(10, 5))
    p.drawLine(QPointF(10, 5), QPointF(10, 7))
    p.drawLine(QPointF(10, 5), QPointF(16, 5)); p.drawLine(QPointF(16, 5), QPointF(16, 7))


def _monitor(p, c):
    p.drawRoundedRect(QRectF(3, 4, 18, 16), 2.5, 2.5)
    p.drawLine(7, 9, 10, 12); p.drawLine(10, 12, 7, 15)
    p.drawLine(12, 15, 17, 15)


def _csv(p, c):
    path = QPainterPath(QPointF(6, 3)); path.lineTo(14, 3); path.lineTo(19, 8); path.lineTo(19, 21)
    path.lineTo(6, 21); path.closeSubpath()
    p.drawPath(path)
    p.drawLine(14, 3, 14, 8); p.drawLine(14, 8, 19, 8)
    p.drawLine(9, 12, 16, 12); p.drawLine(9, 15, 16, 15); p.drawLine(9, 18, 13, 18)


def _help(p, c):
    p.drawEllipse(QRectF(3, 3, 18, 18))
    path = QPainterPath(QPointF(9.2, 9.5))
    path.cubicTo(9.2, 6.2, 14.8, 6.2, 14.8, 9.5)
    path.cubicTo(14.8, 11.8, 12, 11.8, 12, 14.2)
    p.drawPath(path)
    p.save(); p.setBrush(c); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(12, 17.4), 1.3, 1.3); p.restore()


_DRAW = {
    "new": (_new, ACCENT), "open": (_open, ACCENT), "save": (_save, ACCENT), "csv": (_csv, ACCENT),
    "connect": (_connect, LINK), "disconnect": (_disconnect, DANGER),
    "setup": (_setup, POLL), "read": (_read, POLL), "pause": (_pause, POLL),
    "bacnet": (_bacnet, BAC),
    "help": (_help, GREEN),
    "tile": (_tile, ACCENT), "tabs": (_tabs, ACCENT), "monitor": (_monitor, ACCENT),
}


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    draw, color = _DRAW[name]
    ic = QIcon()
    for s in (24, 48):
        ic.addPixmap(_paint(draw, color, s), QIcon.Normal)
        ic.addPixmap(_paint(draw, "#9aa4b1", s), QIcon.Disabled)
    return ic


ASSETS = __import__("os").path.join(__import__("os").path.dirname(__file__), "assets")


@lru_cache(maxsize=None)
def app_icon() -> QIcon:
    """Energy Tracks 'ET' mark on a white rounded tile."""
    import os
    ic = QIcon()
    src = QPixmap(os.path.join(ASSETS, "icon.png"))
    for size in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(src.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    return ic


def logo_pixmap(height: int = 64) -> QPixmap:
    import os
    pm = QPixmap(os.path.join(ASSETS, "logo.png"))
    return pm.scaledToHeight(height, Qt.SmoothTransformation)


@lru_cache(maxsize=None)
def doc_icon() -> QIcon:
    """Document-with-grid icon used on poll and chart window title bars."""
    pm = QPixmap(32, 32); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    page = QPainterPath(QPointF(6, 3)); page.lineTo(21, 3); page.lineTo(27, 9); page.lineTo(27, 29)
    page.lineTo(6, 29); page.closeSubpath()
    p.setPen(QPen(QColor(CHARCOAL), 1.6)); p.setBrush(QColor("#FFFFFF")); p.drawPath(page)
    fold = QPainterPath(QPointF(21, 3)); fold.lineTo(21, 9); fold.lineTo(27, 9)
    p.setBrush(Qt.NoBrush); p.drawPath(fold)
    p.setPen(QPen(QColor(GREEN), 1.6))
    for y in (13, 17.5, 22, 26):
        p.drawLine(QPointF(9.5, y), QPointF(23.5, y))
    p.drawLine(QPointF(14.5, 12), QPointF(14.5, 26))
    p.end()
    return QIcon(pm)
