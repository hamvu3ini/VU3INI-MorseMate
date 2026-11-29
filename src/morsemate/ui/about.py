"""Help > About dialog."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QTextBrowser, QVBoxLayout

from ..version import BUILD_DATE, CONTACT_EMAIL, VERSION
from .legal import CREDITS_HTML
from .logo import circular_logo

LICENSES_HTML = """
<p><b>Open-source licences</b></p>
<ul>
<li>deepcw-engine models &amp; HamNoise &mdash; MIT License, &copy; 2026 e04 (see models/LICENSE-deepcw-engine.txt,
bin/hamnoise/LICENSE-HamNoise.txt)</li>
<li>Hamlib 4.7.2 &mdash; LGPL-2.1+ library, GPL-2.0+ utilities (bin/hamlib/COPYING*.txt); unmodified binaries, source at
github.com/Hamlib/Hamlib</li>
<li>ONNX Runtime &mdash; MIT; NumPy &mdash; BSD-3; PySerial &mdash; BSD-3; sounddevice &mdash; MIT; PortAudio &mdash; MIT</li>
<li>PySide6 / Qt &mdash; LGPL-3.0 (dynamically linked)</li>
<li>Python &mdash; PSF License</li>
</ul>
"""


class AboutDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("About VU3INI MorseMate")
        self.resize(560, 560)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        logo = QLabel()
        logo.setObjectName("AboutLogo")
        logo.setPixmap(circular_logo(96, "#ffb347", 3, self.devicePixelRatioF()))
        top.addWidget(logo)
        info = QLabel(
            f"<h2 style='margin:0'>VU3INI MorseMate</h2>"
            f"<p>Version {VERSION}<br>Build date: {BUILD_DATE}<br>"
            f"&copy; 2026 Sasanka Boruah &mdash; VU3INI. All rights reserved.<br>"
            f"Contact: <a href='mailto:{CONTACT_EMAIL}'>{CONTACT_EMAIL}</a></p>")
        info.setObjectName("AboutInfo")
        info.setTextFormat(Qt.RichText)
        info.setOpenExternalLinks(True)
        info.setTextInteractionFlags(Qt.TextBrowserInteraction)
        top.addWidget(info, 1)
        lay.addLayout(top)
        body = QTextBrowser()
        body.setOpenExternalLinks(True)
        body.setHtml(CREDITS_HTML + LICENSES_HTML)
        lay.addWidget(body, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
