"""Scrolling FFT waterfall + spectrum (200-1500 Hz) with clickable decode marker."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

FMIN, FMAX = 200.0, 1500.0


def _interp_map(stops: list[tuple[float, tuple[int, int, int]]]) -> np.ndarray:
    xs = np.array([s[0] for s in stops])
    cols = np.array([s[1] for s in stops], float)
    t = np.linspace(0, 1, 256)
    lut = np.stack([np.interp(t, xs, cols[:, i]) for i in range(3)], axis=1)
    return lut.astype(np.uint8)


COLORMAPS = {
    "Viridis": _interp_map([(0, (68, 1, 84)), (0.25, (59, 82, 139)), (0.5, (33, 145, 140)),
                            (0.75, (94, 201, 98)), (1, (253, 231, 37))]),
    "Magma": _interp_map([(0, (0, 0, 4)), (0.25, (81, 18, 124)), (0.5, (183, 55, 121)),
                          (0.75, (252, 137, 97)), (1, (252, 253, 191))]),
    "Classic Amber": _interp_map([(0, (8, 10, 14)), (0.35, (40, 25, 5)), (0.6, (150, 80, 0)),
                                  (0.85, (255, 170, 30)), (1, (255, 240, 200))]),
    "Monochrome Green": _interp_map([(0, (0, 6, 0)), (0.4, (0, 50, 10)), (0.75, (30, 200, 60)), (1, (210, 255, 210))]),
}


class WaterfallWidget(QWidget):
    markerChanged = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Waterfall")
        self.setMinimumHeight(170)
        self.setMouseTracking(True)
        self.freqs = np.linspace(FMIN, FMAX, 278)
        self.history = 220
        self.data = np.full((self.history, len(self.freqs)), -120.0, np.float32)
        self.lut = COLORMAPS["Classic Amber"]
        self.marker = 600.0
        self.bandwidth = 250.0
        self.skim: list[float] = []
        self.spectrum_h = 52
        self.floor_db = -100.0
        self.span_db = 50.0
        self.hover_hz: float | None = None
        self.bg = QColor("#0e1318")
        self.fg = QColor("#e6edf3")
        self.accent = QColor("#4dd0e1")
        self._img: QImage | None = None

    def set_theme(self, bg: str, fg: str, accent: str) -> None:
        self.bg, self.fg, self.accent = QColor(bg), QColor(fg), QColor(accent)
        self.update()

    def set_colormap(self, name: str) -> None:
        self.lut = COLORMAPS.get(name, COLORMAPS["Classic Amber"])
        self._img = None
        self.update()

    def set_axis(self, freqs: np.ndarray) -> None:
        if len(freqs) != len(self.freqs) or not np.allclose(freqs, self.freqs):
            self.freqs = np.asarray(freqs, float)
            self.data = np.full((self.history, len(self.freqs)), -120.0, np.float32)

    def set_marker(self, hz: float) -> None:
        self.marker = float(np.clip(hz, FMIN, FMAX))
        self.update()

    def set_bandwidth(self, bw: float) -> None:
        self.bandwidth = float(bw)
        self.update()

    def set_skim(self, freqs: list[float]) -> None:
        self.skim = list(freqs)
        self.update()

    def add_row(self, row: np.ndarray) -> None:
        if len(row) != self.data.shape[1]:
            return
        self.data = np.roll(self.data, 1, axis=0)
        self.data[0] = row
        # auto-range on the recent noise floor
        recent = self.data[:30]
        floor = float(np.percentile(recent[recent > -119], 30)) if np.any(recent > -119) else -100.0
        self.floor_db = 0.9 * self.floor_db + 0.1 * (floor - 5)
        self._img = None
        self.update()

    # ---------------------------------------------------------------- geometry
    def _x_for(self, hz: float) -> float:
        return (hz - FMIN) / (FMAX - FMIN) * self.width()

    def _hz_for(self, x: float) -> float:
        return FMIN + x / max(1, self.width()) * (FMAX - FMIN)

    def _image(self) -> QImage:
        if self._img is None:
            norm = np.clip((self.data - self.floor_db) / self.span_db, 0, 1)
            idx = (norm * 255).astype(np.uint8)
            rgb = self.lut[idx]
            rgba = np.dstack([rgb, np.full(idx.shape, 255, np.uint8)])
            rgba = np.ascontiguousarray(rgba)
            self._img = QImage(rgba.data, rgba.shape[1], rgba.shape[0], rgba.shape[1] * 4,
                               QImage.Format_RGBA8888).copy()
        return self._img

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        sh = self.spectrum_h
        p.fillRect(self.rect(), self.bg)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(0, sh, w, h - sh), self._image())
        # spectrum (average of last rows)
        p.setRenderHint(QPainter.Antialiasing, True)
        spec = self.data[:4].mean(axis=0)
        norm = np.clip((spec - self.floor_db) / self.span_db, 0, 1)
        pts = [QPointF(i / (len(norm) - 1) * w, sh - 4 - v * (sh - 10)) for i, v in enumerate(norm)]
        p.setPen(QPen(self.accent, 1.4))
        p.drawPolyline(QPolygonF(pts))
        # frequency ticks
        p.setFont(QFont("Segoe UI", 7))
        for f in range(200, 1501, 100):
            x = self._x_for(f)
            p.setPen(QPen(QColor(self.fg.red(), self.fg.green(), self.fg.blue(), 90), 1))
            p.drawLine(int(x), 0, int(x), 6)
            if f % 200 == 0:
                p.setPen(self.fg)
                p.drawText(int(x) + 2, 12, f"{f}")
        # bandwidth band + marker
        x0, x1 = self._x_for(self.marker - self.bandwidth / 2), self._x_for(self.marker + self.bandwidth / 2)
        p.fillRect(QRectF(x0, 0, x1 - x0, h), QColor(77, 208, 225, 45))
        p.setPen(QPen(QColor("#ff4d4d"), 2))
        xm = self._x_for(self.marker)
        p.drawLine(int(xm), 0, int(xm), h)
        p.setPen(QColor("#ffffff"))
        p.drawText(int(xm) + 4, sh - 2, f"{self.marker:.0f} Hz")
        # skimmer channels
        p.setPen(QPen(QColor("#5fd38d"), 1, Qt.DashLine))
        for f in self.skim:
            xs = self._x_for(f)
            p.drawLine(int(xs), sh, int(xs), h)
        if self.hover_hz is not None:
            p.setPen(QPen(QColor(255, 255, 255, 120), 1, Qt.DotLine))
            xh = self._x_for(self.hover_hz)
            p.drawLine(int(xh), sh, int(xh), h)
            p.drawText(int(xh) + 4, h - 4, f"{self.hover_hz:.0f}")
        p.end()

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            hz = self._hz_for(e.position().x())
            self.set_marker(hz)
            self.markerChanged.emit(self.marker)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        self.hover_hz = self._hz_for(e.position().x())
        if e.buttons() & Qt.LeftButton:
            self.set_marker(self.hover_hz)
            self.markerChanged.emit(self.marker)
        self.update()

    def leaveEvent(self, e) -> None:  # noqa: N802
        self.hover_hz = None
        self.update()

    def wheelEvent(self, e) -> None:  # noqa: N802
        step = 10 if e.angleDelta().y() > 0 else -10
        self.set_marker(self.marker + step)
        self.markerChanged.emit(self.marker)
