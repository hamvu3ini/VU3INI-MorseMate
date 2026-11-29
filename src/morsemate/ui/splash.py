"""4" x 3" (384 x 288 px @ 96 DPI) frameless, rounded, modal Terms-of-Use splash gate."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout)

from ..version import VERSION
from .legal import CREDITS_HTML, TERMS_HTML
from .logo import circular_logo

SPLASH_W, SPLASH_H = 384, 288   # 4 in x 3 in at 96 DPI
RADIUS = 16


class TermsSplash(QDialog):
    """Returns QDialog.Accepted only when 'Agree & Continue (OK)' is clicked.

    Escape, Alt+F4 or any close attempt counts as *decline* (the app then exits)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TermsSplash")
        self.setWindowTitle("VU3INI MorseMate - Terms of Use")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setFixedSize(SPLASH_W, SPLASH_H)
        self.agreed = False
        self._drag: QPoint | None = None
        self.setStyleSheet("""
            QLabel { background: transparent; color: #f3f6fa; }
            QLabel#SplashTitle { font-size: 15pt; font-weight: 800; color: #ffcf6e; }
            QLabel#SplashSub { font-size: 8pt; color: #cfe3ff; }
            QTextBrowser { background: rgba(8,20,38,0.72); color: #e9f1fb; border: 1px solid rgba(255,255,255,0.25);
                           border-radius: 8px; font-size: 7.5pt; padding: 2px 4px; }
            QPushButton { border-radius: 7px; padding: 4px 10px; font-size: 8.5pt; }
            QPushButton#Agree { background: #ffb347; color: #111; font-weight: 800; border: none; }
            QPushButton#Agree:hover { background: #ffc56e; }
            QPushButton#Exit { background: rgba(255,255,255,0.12); color: #fff; border: 1px solid rgba(255,255,255,0.35); }
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.logo = QLabel()
        self.logo.setObjectName("SplashLogo")
        self.logo.setPixmap(circular_logo(64, "#ffcf6e", 2.5, self.devicePixelRatioF()))
        self.logo.setFixedSize(64, 64)
        top.addWidget(self.logo, 0, Qt.AlignVCenter)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        t = QLabel("VU3INI MorseMate")
        t.setObjectName("SplashTitle")
        v = QLabel(f"Version {VERSION}  •  CW decoder • keyer • logger")
        v.setObjectName("SplashSub")
        c = QLabel("Created by Sasanka Boruah (VU3INI)")
        c.setObjectName("SplashSub")
        c.setStyleSheet("font-weight:700; color:#ffffff;")
        for w in (t, v, c):
            titles.addWidget(w)
        top.addLayout(titles, 1)
        lay.addLayout(top)

        self.text = QTextBrowser()
        self.text.setObjectName("TermsText")
        self.text.setOpenExternalLinks(True)
        self.text.setHtml(CREDITS_HTML + TERMS_HTML)
        lay.addWidget(self.text, 1)

        row = QHBoxLayout()
        self.exit_btn = QPushButton("Exit")
        self.exit_btn.setObjectName("Exit")
        self.exit_btn.clicked.connect(self.reject)
        self.agree_btn = QPushButton("Agree && Continue (OK)")
        self.agree_btn.setObjectName("Agree")
        self.agree_btn.setDefault(True)
        self.agree_btn.clicked.connect(self._agree)
        row.addWidget(self.exit_btn)
        row.addStretch(1)
        row.addWidget(self.agree_btn)
        lay.addLayout(row)

    def _agree(self) -> None:
        self.agreed = True
        self.accept()

    def done(self, result: int) -> None:  # noqa: D401 - any non-agree close is a decline
        if result == QDialog.Accepted and not self.agreed:
            result = QDialog.Rejected
        super().done(result)

    # rounded "cover image" style background
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, RADIUS, RADIUS)
        g = QLinearGradient(0, 0, r.width(), r.height())
        g.setColorAt(0.0, QColor("#0b3d91"))
        g.setColorAt(0.55, QColor("#1565c0"))
        g.setColorAt(1.0, QColor("#7b1e1e"))
        p.fillPath(path, g)
        # subtle Morse dash pattern
        p.setClipPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 22), 4, Qt.SolidLine, Qt.RoundCap))
        y = 30
        pattern = [1, 3, 1, 1, 3, 3, 1]
        x = 200.0
        for i, u in enumerate(pattern * 3):
            p.drawLine(int(x), y + (i // 7) * 16, int(x + u * 6), y + (i // 7) * 16)
            x += u * 6 + 8
            if x > r.width():
                x = 200.0
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 207, 110, 160), 1.2))
        p.drawPath(path)
        p.end()

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        self._drag = None
