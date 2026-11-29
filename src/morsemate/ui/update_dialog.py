"""Software update dialog: check GitHub, show what's new, download with progress, install."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QTextBrowser, QVBoxLayout)

from .. import updater
from ..version import VERSION
from .info import InfoIcon
from .logo import circular_logo

KIND_TEXT = {
    "installer": "Installed copy - the new Setup will run silently and MorseMate will restart by itself.",
    "git": "Git checkout - the update is pulled with git.",
    "source": "Source copy - new program files are copied in; your .venv, settings, logs and macros are kept.",
}


class _Bridge(QObject):
    checked = Signal(object)
    progress = Signal(int, int)
    finished = Signal(bool, str)


class UpdateDialog(QDialog):
    """``info`` may be given (from a background check) or the dialog checks by itself."""

    def __init__(self, repo: str, offline_lock: bool, parent=None, info: updater.UpdateInfo | None = None,
                 fetch=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("MorseMate updates")
        self.resize(620, 520)
        self.repo = repo
        self.offline_lock = offline_lock
        self.fetch = fetch or updater._get
        self.info: updater.UpdateInfo | None = None
        self.cancel = threading.Event()
        self.result_message = ""
        self.installed = False
        self.skip_requested = False
        self.bridge = _Bridge()
        self.bridge.checked.connect(self._show_info)
        self.bridge.progress.connect(self._progress)
        self.bridge.finished.connect(self._finished)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(circular_logo(56, "#ffb347", 2, self.devicePixelRatioF()))
        top.addWidget(logo)
        self.headline = QLabel("Checking GitHub for updates...")
        self.headline.setObjectName("UpdateHeadline")
        self.headline.setWordWrap(True)
        self.headline.setStyleSheet("font-size:12pt; font-weight:700;")
        top.addWidget(self.headline, 1)
        lay.addLayout(top)
        self.sub = QLabel(f"Installed version: {VERSION}   |   Source: github.com/{repo}")
        self.sub.setObjectName("Subtle")
        self.sub.setWordWrap(True)
        lay.addWidget(self.sub)
        self.notes = QTextBrowser()
        self.notes.setObjectName("ReleaseNotes")
        self.notes.setOpenExternalLinks(True)
        lay.addWidget(self.notes, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        self.check_btn = QPushButton("Check again")
        self.skip_btn = QPushButton("Skip this version")
        self.page_btn = QPushButton("Open GitHub page")
        self.install_btn = QPushButton("Download && install")
        self.install_btn.setObjectName("Primary")
        self.close_btn = QPushButton("Close")
        row.addWidget(self.check_btn)
        row.addWidget(self.page_btn)
        row.addWidget(InfoIcon("updates"))
        row.addStretch(1)
        row.addWidget(self.skip_btn)
        row.addWidget(self.install_btn)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.install_btn.setEnabled(False)
        self.skip_btn.setEnabled(False)
        self.check_btn.clicked.connect(self.start_check)
        self.install_btn.clicked.connect(self.start_install)
        self.skip_btn.clicked.connect(self._skip)
        self.page_btn.clicked.connect(self._open_page)
        self.close_btn.clicked.connect(self._close)
        if info is not None:
            self._show_info(info)
        else:
            self.start_check()

    # ------------------------------------------------------------------ check
    def start_check(self) -> None:
        self.headline.setText("Checking GitHub for updates...")
        self.install_btn.setEnabled(False)
        self.check_btn.setEnabled(False)

        def work():
            self.bridge.checked.emit(updater.check_software(self.repo, self.offline_lock, self.fetch))
        threading.Thread(target=work, daemon=True).start()

    def _show_info(self, info: updater.UpdateInfo) -> None:
        self.info = info
        self.check_btn.setEnabled(True)
        self.headline.setText(info.summary())
        where = f"release {info.tag}" if info.from_release else "main branch"
        self.sub.setText(f"Installed: {info.current}   |   Latest: {info.latest or '-'} ({where})   |   "
                         f"{KIND_TEXT.get(info.kind, '')}")
        notes = info.notes.strip() or "_No release notes._"
        self.notes.setMarkdown(f"## What's new in {info.latest or '-'}\n\n{notes}" if info.available else notes)
        self.install_btn.setEnabled(info.can_install)
        self.skip_btn.setEnabled(info.available)
        self.page_btn.setEnabled(bool(info.html_url))

    # ------------------------------------------------------------------ install
    def start_install(self) -> None:
        if not self.info or not self.info.can_install:
            return
        self.cancel.clear()
        self.install_btn.setEnabled(False)
        self.check_btn.setEnabled(False)
        self.skip_btn.setEnabled(False)
        self.close_btn.setText("Cancel")
        self.bar.show()
        self.bar.setValue(0)
        self.bar.setFormat("Downloading... %p%")
        info = self.info

        def work():
            try:
                msg = updater.apply_update(info, progress=lambda d, t: self.bridge.progress.emit(d, t),
                                           cancel=self.cancel)
                self.bridge.finished.emit(True, msg)
            except Exception as exc:  # noqa: BLE001
                self.bridge.finished.emit(False, str(exc))
        threading.Thread(target=work, daemon=True).start()

    def _progress(self, done: int, total: int) -> None:
        if total:
            self.bar.setValue(int(done * 100 / total))
        else:
            self.bar.setRange(0, 0)

    def _finished(self, ok: bool, msg: str) -> None:
        self.bar.setRange(0, 100)
        self.bar.setValue(100 if ok else 0)
        self.bar.setFormat("Done" if ok else "Failed")
        self.close_btn.setText("Close")
        self.result_message = msg
        self.headline.setText(msg if ok else f"Update failed: {msg}")
        self.check_btn.setEnabled(True)
        if not ok:
            self.install_btn.setEnabled(bool(self.info and self.info.can_install))
            return
        self.installed = True
        if self.info.kind == "installer":
            # the silent installer closes this program and starts the new version
            QApplication.instance().closeAllWindows()
            return
        self.install_btn.setText("Restart MorseMate now")
        self.install_btn.setEnabled(True)
        self.install_btn.clicked.disconnect()
        self.install_btn.clicked.connect(self._restart)

    def _restart(self) -> None:
        updater.restart_source_app()
        QApplication.instance().closeAllWindows()

    # ------------------------------------------------------------------ misc
    def _skip(self) -> None:
        self.skip_requested = True
        self.accept()

    def _open_page(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.info and self.info.html_url:
            QDesktopServices.openUrl(QUrl(self.info.html_url))

    def _close(self) -> None:
        if self.close_btn.text() == "Cancel":
            self.cancel.set()
            return
        self.accept()

    def closeEvent(self, e) -> None:  # noqa: N802
        self.cancel.set()
        super().closeEvent(e)


def needs_daily_check(last_iso: str) -> bool:
    import datetime as dt
    if not last_iso:
        return True
    try:
        last = dt.datetime.fromisoformat(last_iso)
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=dt.timezone.utc)
    return dt.datetime.now(dt.timezone.utc) - last > dt.timedelta(hours=20)

