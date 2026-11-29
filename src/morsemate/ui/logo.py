"""Circular VU3INI logo rendering."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap

from ..paths import assets_dir


def logo_path():
    return assets_dir() / "vu3ini_logo.png"


def circular_logo(size: int, ring_color: str = "#ffb347", ring_width: float = 2.0, dpr: float = 1.0) -> QPixmap:
    """Crop the logo to a circle (centre-cropped, smooth-scaled) with an optional ring."""
    px = int(size * dpr)
    src = QImage(str(logo_path()))
    out = QPixmap(px, px)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    inset = ring_width * dpr / 2
    path.addEllipse(QRectF(inset, inset, px - 2 * inset, px - 2 * inset))
    p.setClipPath(path)
    if not src.isNull():
        side = min(src.width(), src.height())
        crop = src.copy((src.width() - side) // 2, (src.height() - side) // 2, side, side)
        p.fillRect(out.rect(), QColor("#ffffff"))
        p.drawImage(QRectF(0, 0, px, px), crop.scaled(px, px, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
    else:
        p.fillRect(out.rect(), QColor("#1e88e5"))
        p.setPen(QColor("white"))
        p.drawText(out.rect(), Qt.AlignCenter, "VU3INI")
    p.setClipping(False)
    if ring_width > 0:
        p.setPen(QPen(QColor(ring_color), ring_width * dpr))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(inset, inset, px - 2 * inset, px - 2 * inset))
    p.end()
    out.setDevicePixelRatio(dpr)
    return out
