"""Main application window."""
from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import logging
import os
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSlider, QSpinBox, QSplitter, QStatusBar,
                               QTextEdit, QVBoxLayout, QWidget)

from .. import adif, audio, i18n, timefmt
from ..compute import ComputeManager
from ..config import Settings, save_settings
from ..deepcw import DecodeUpdate
from ..engine import Callbacks, DecodeEngine, EngineConfig
from ..macros import expand
from ..morse import normalise_text
from ..rig import RIG_PROFILES, RigError, create_rig
from ..rig.ports import scan_ports, suggest_ports
from ..version import FOOTER_TEXT, VERSION
from . import theme as themes
from .about import AboutDialog
from .help_window import HelpWindow
from .info import InfoIcon, with_info
from .logo import circular_logo
from .settings_dialog import SettingsDialog
from .waterfall import WaterfallWidget

log = logging.getLogger(__name__)
tr = i18n.tr
BANDWIDTHS = (100, 150, 200, 250, 300, 400, 500, 600, 800)


class EngineBridge(QObject):
    text = Signal(object)
    waterfall = Signal(object)
    wpm = Signal(float)
    level = Signal(float)
    banner = Signal(str)
    skimmer = Signal(float, str)
    device = Signal(str)
    finished = Signal()


class RigBridge(QObject):
    state = Signal(object)
    error = Signal(str)
    connected = Signal(object)
    tx_progress = Signal(int, int)       # job id, chars sent
    tx_done = Signal(int, bool)
    swr_sample = Signal(float)
    test_done = Signal(str, str)         # kind ("tune" | "swr"), message
    update_info = Signal(object)         # updater.UpdateInfo from the background check


def format_timestamp(fmt: str, when: dt.datetime | None = None, zone: str = "UTC") -> str:
    """Timestamp in the chosen time zone (see morsemate.timefmt)."""
    return timefmt.format_timestamp(fmt, zone, when)


class RxPane(QTextEdit):
    """Decoded text with tentative (dim) tail and double-click capture."""
    captured = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RxText")
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.tentative_start = 0
        self.fmt_conf = QTextCharFormat()
        self.fmt_tent = QTextCharFormat()
        self.fmt_time = QTextCharFormat()
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    MAX_SEGMENTS = 20000

    def set_colors(self, confirmed: str, tentative: str, muted: str) -> None:
        self.fmt_conf.setForeground(QColor(confirmed))
        self.fmt_tent.setForeground(QColor(tentative))
        self.fmt_tent.setFontItalic(True)
        self.fmt_time.setForeground(QColor(muted))
        self.rerender()

    def rerender(self) -> None:
        """Redraw all confirmed text with the current formats (theme change)."""
        segs = getattr(self, "segments", [])
        tent = getattr(self, "tentative", "")
        super().clear()
        c = self._end_cursor()
        for kind, text in segs:
            c.insertText(text, self.fmt_time if kind == "t" else self.fmt_conf)
        self.tentative_start = c.position()
        if tent:
            c.insertText(tent, self.fmt_tent)

    def clear(self) -> None:  # noqa: D102
        self.segments = []
        self.tentative = ""
        super().clear()
        self.tentative_start = 0

    def _end_cursor(self) -> QTextCursor:
        c = self.textCursor()
        c.movePosition(QTextCursor.End)
        return c

    def clear_tentative(self) -> None:
        c = self.textCursor()
        c.setPosition(self.tentative_start)
        c.movePosition(QTextCursor.End, QTextCursor.KeepAnchor)
        c.removeSelectedText()

    def add(self, committed: str, tentative: str, stamp: str | None = None) -> None:
        bar = self.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self.clear_tentative()
        c = self._end_cursor()
        if not hasattr(self, "segments"):
            self.segments = []
        if stamp is not None:
            if self.tentative_start > 0:
                c.insertText("\n", self.fmt_conf)
                self.segments.append(("c", "\n"))
            c.insertText(f"[{stamp}] ", self.fmt_time)
            self.segments.append(("t", f"[{stamp}] "))
        if committed:
            c.insertText(committed, self.fmt_conf)
            self.segments.append(("c", committed))
        if len(self.segments) > self.MAX_SEGMENTS:
            self.segments = self.segments[-self.MAX_SEGMENTS // 2:]
        self.tentative_start = c.position()
        self.tentative = tentative
        if tentative:
            c.insertText(tentative, self.fmt_tent)
        if at_bottom:
            bar.setValue(bar.maximum())

    def confirmed_text(self) -> str:
        return self.toPlainText()[: self.tentative_start]

    def word_at(self, pos) -> str:
        c = self.cursorForPosition(pos)
        c.select(QTextCursor.WordUnderCursor)
        word = c.selectedText()
        # include '/' portable suffixes
        text = self.toPlainText()
        s, e = c.selectionStart(), c.selectionEnd()
        while s > 0 and text[s - 1] not in " \n[]":
            s -= 1
        while e < len(text) and text[e] not in " \n[]":
            e += 1
        return text[s:e].strip() or word

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        w = self.word_at(e.position().toPoint())
        if w:
            self.captured.emit(w)
        super().mouseDoubleClickEvent(e)

    def _menu(self, pos) -> None:
        w = self.word_at(pos)
        m = self.createStandardContextMenu()
        if w:
            m.addSeparator()
            a1 = QAction(f"Use '{w}' as Call", m)
            a1.triggered.connect(lambda: self.captured.emit("CALL:" + w))
            a2 = QAction(f"Use '{w}' as RST rcvd", m)
            a2.triggered.connect(lambda: self.captured.emit("RST:" + w))
            m.addAction(a1)
            m.addAction(a2)
        m.exec(self.viewport().mapToGlobal(pos))


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, compute: ComputeManager | None = None, start_hardware: bool = True) -> None:
        super().__init__()
        self.s = settings
        i18n.load(settings.language)
        self.setWindowTitle(f"VU3INI MorseMate {VERSION}")
        self.resize(1280, 860)
        self.compute = compute or ComputeManager(settings.compute_mode, settings.cuda_device, settings.cpu_threads,
                                                 settings.oom_fallback)
        self.pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="rig")
        self.rig = None
        self.engine: DecodeEngine | None = None
        self.monitor = None
        self.recorder = None
        self.bridge = EngineBridge()
        self.rbridge = RigBridge()
        self.last_rx_time = None
        self.transcript_file: Path | None = None
        self.tx_jobs: dict[int, tuple[int, int]] = {}   # job id -> (doc start, length)
        self.job_seq = 0
        self.help_window: HelpWindow | None = None
        from ..rig.swr import TxTestGuard
        self.tx_guard = TxTestGuard()
        self.last_swr = None
        self._build_ui()
        self._wire()
        self.apply_theme(self.s.theme)
        self.apply_fonts()
        self._refresh_ports()
        self._refresh_audio()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.clock.start(1000)
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_rig)
        self._tick()
        if self.s.window_geometry:
            try:
                self.restoreGeometry(bytes.fromhex(self.s.window_geometry))
            except ValueError:
                pass
        self._start_hardware = start_hardware
        self.pending_update = None
        if start_hardware and not os.environ.get("MORSEMATE_NO_UPDATE_CHECK"):
            QTimer.singleShot(5000, self.startup_update_check)

    # ================================================================ UI
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 4)
        root.setSpacing(6)
        self.setCentralWidget(central)

        # ---- header
        header = QFrame()
        header.setObjectName("Header")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(10, 6, 10, 6)
        self.logo = QLabel()
        self.logo.setObjectName("HeaderLogo")
        self.logo.setFixedSize(44, 44)
        self.logo.setPixmap(circular_logo(44, "#ffb347", 2, self.devicePixelRatioF()))
        hl.addWidget(self.logo)
        self.title = QLabel("VU3INI MorseMate")
        self.title.setObjectName("Title")
        hl.addWidget(self.title)
        self.badge = QLabel()
        self.badge.setObjectName("Badge")
        hl.addWidget(self.badge)
        self.banner = QLabel()
        self.banner.setObjectName("Banner")
        self.banner.hide()
        hl.addWidget(self.banner, 1)
        hl.addStretch(1)
        self.theme_btn = QPushButton()
        self.theme_btn.setObjectName("ThemeToggle")
        self.theme_btn.setToolTip("Toggle Dark / Light theme (Ctrl+D)")
        self.settings_btn = QPushButton(tr("settings", "Settings"))
        self.help_btn = QPushButton(tr("help", "Help (F1)"))
        self.about_btn = QPushButton(tr("about", "About"))
        self.update_btn = QPushButton("\u21e9 Updates")
        self.update_btn.setObjectName("UpdateButton")
        for b, key in ((self.theme_btn, "theme"), (self.settings_btn, "settings"), (self.update_btn, "updates"),
                       (self.help_btn, None), (self.about_btn, None)):
            hl.addWidget(b)
            if key:
                hl.addWidget(InfoIcon(key))
        root.addWidget(header)

        # ---- rig strip
        strip = QFrame()
        strip.setObjectName("RigStrip")
        g = QGridLayout(strip)
        g.setContentsMargins(10, 6, 10, 6)
        g.setHorizontalSpacing(8)
        self.rig_combo = QComboBox()
        for k in RIG_PROFILES:
            self.rig_combo.addItem(k, k)
        self.rig_combo.setCurrentIndex(max(0, self.rig_combo.findData(self.s.rig)))
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(170)
        self.port_refresh = QPushButton("↻")
        self.port_refresh.setToolTip("Rescan COM ports and audio devices")
        self.audio_combo = QComboBox()
        self.audio_combo.setMinimumWidth(200)
        self.connect_btn = QPushButton(tr("connect", "Connect"))
        self.connect_btn.setObjectName("Primary")
        self.vfo_a = QPushButton("VFO A")
        self.vfo_b = QPushButton("VFO B")
        for b in (self.vfo_a, self.vfo_b):
            b.setCheckable(True)
        self.vfo_a.setChecked(True)
        self.freq = QLabel("--.---.---")
        self.freq.setObjectName("Freq")
        self.freq_edit = QLineEdit()
        self.freq_edit.setPlaceholderText("kHz")
        self.freq_edit.setFixedWidth(90)
        self.freq_edit.setToolTip("Type a frequency in kHz and press Enter")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["CW", "CW-R"])
        self.filter_combo = QComboBox()
        self.filter_combo.addItems(["FIL1", "FIL2", "FIL3"])
        self.wpm_slider = QSlider(Qt.Horizontal)
        self.wpm_slider.setRange(5, 50)
        self.wpm_slider.setValue(self.s.wpm)
        self.wpm_slider.setFixedWidth(120)
        self.wpm_spin = QSpinBox()
        self.wpm_spin.setRange(5, 50)
        self.wpm_spin.setValue(self.s.wpm)
        self.wpm_spin.setSuffix(" WPM")
        self.bkin = QComboBox()
        self.bkin.addItems(["Off", "Semi", "Full"])
        self.bkin.setCurrentText(self.s.break_in)
        self.pitch = QSpinBox()
        self.pitch.setRange(400, 900)
        self.pitch.setSingleStep(10)
        self.pitch.setValue(self.s.pitch_hz)
        self.pitch.setSuffix(" Hz")
        self.abort_btn = QPushButton(tr("abort", "TX ABORT (ESC)"))
        self.abort_btn.setObjectName("Danger")
        row1 = [(QLabel("Rig"), self.rig_combo, "rig"), (QLabel("COM"), self.port_combo, "com"),
                (None, self.port_refresh, "refresh"), (QLabel("Audio in"), self.audio_combo, "audio_in"),
                (None, self.connect_btn, "connect")]
        col = 0
        for lbl, w, key in row1:
            if lbl:
                g.addWidget(lbl, 0, col)
                col += 1
            g.addWidget(with_info(w, key), 0, col)
            col += 1
        g.addWidget(self.vfo_a, 0, col)
        g.addWidget(with_info(self.vfo_b, "vfo"), 0, col + 1)
        g.addWidget(self.freq, 0, col + 2, 2, 1)
        g.addWidget(with_info(self.freq_edit, "freq"), 0, col + 3)
        g.addWidget(with_info(self.abort_btn, "abort"), 0, col + 4, 2, 1)
        r2 = [(QLabel("Mode"), self.mode_combo, "mode"), (QLabel("Filter"), self.filter_combo, "filter"),
              (QLabel("Keyer"), self.wpm_slider, None), (None, self.wpm_spin, "wpm"),
              (QLabel("BK-IN"), self.bkin, "bkin"), (QLabel("Pitch"), self.pitch, "pitch")]
        h2 = QHBoxLayout()
        for lbl, w, key in r2:
            if lbl:
                h2.addWidget(lbl)
            h2.addWidget(w)
            if key:
                h2.addWidget(InfoIcon(key))
                h2.addSpacing(4)
        self.tune_btn = QPushButton("TUNE")
        self.tune_btn.setObjectName("TuneButton")
        self.tune_btn.setToolTip("Start the radio's internal antenna tuner (ATU)")
        self.swr_btn = QPushButton("TEST SWR")
        self.swr_btn.setObjectName("SwrButton")
        self.swr_btn.setToolTip("Transmit a short low-power carrier and read the SWR (Settings > Radio)")
        self.swr_lbl = QLabel("SWR --")
        self.swr_lbl.setObjectName("SwrLabel")
        self.swr_lbl.setMinimumWidth(80)
        h2.addSpacing(12)
        h2.addWidget(self.tune_btn)
        h2.addWidget(InfoIcon("tune"))
        h2.addWidget(self.swr_btn)
        h2.addWidget(InfoIcon("swr"))
        h2.addWidget(self.swr_lbl)
        h2.addStretch(1)
        g.addLayout(h2, 1, 0, 1, col)
        root.addWidget(strip)

        # ---- waterfall panel
        wpanel = QFrame()
        wpanel.setObjectName("Panel")
        wl = QVBoxLayout(wpanel)
        wl.setContentsMargins(8, 6, 8, 6)
        ctrl = QHBoxLayout()
        self.rx_btn = QPushButton(tr("start_rx", "Start RX (F9)"))
        self.rx_btn.setCheckable(True)
        self.rx_btn.setObjectName("Primary")
        self.autotune_btn = QPushButton(tr("autotune", "Autotune"))
        self.bw_combo = QComboBox()
        for b in BANDWIDTHS:
            self.bw_combo.addItem(f"{b} Hz", b)
        self.bw_combo.setCurrentIndex(max(0, self.bw_combo.findData(self.s.bandwidth_hz)))
        self.marker_lbl = QLabel()
        self.model_combo = QComboBox()
        from ..config import MODEL_CHOICES
        for m in MODEL_CHOICES:
            self.model_combo.addItem(m, m)
        self.model_combo.setCurrentIndex(max(0, self.model_combo.findData(self.s.model)))
        self.nr_chk = QCheckBox("NR")
        self.nr_chk.setToolTip("Neural noise reduction (HamNoise)")
        self.nr_chk.setChecked(self.s.nr_enabled)
        self.level = QProgressBar()
        self.level.setRange(-80, 0)
        self.level.setFixedWidth(110)
        self.level.setTextVisible(False)
        self.level.setValue(-80)
        self.level.setToolTip("Input level (dBFS)")
        self.snr_lbl = QLabel("SNR --")
        self.conf_lbl = QLabel("Conf --")
        self.open_wav = QPushButton("Open WAV...")
        self.rec_btn = QPushButton("● Rec")
        self.rec_btn.setCheckable(True)
        for w, key in ((self.rx_btn, "start_rx"), (self.autotune_btn, "autotune"), (QLabel("BW"), None),
                       (self.bw_combo, "bw"), (self.marker_lbl, "marker"), (self.model_combo, "model"),
                       (self.nr_chk, "nr"), (self.level, "level"), (self.snr_lbl, "snr"), (self.conf_lbl, "conf")):
            ctrl.addWidget(w)
            if key:
                ctrl.addWidget(InfoIcon(key))
                ctrl.addSpacing(3)
        ctrl.addStretch(1)
        ctrl.addWidget(self.open_wav)
        ctrl.addWidget(InfoIcon("open_wav"))
        ctrl.addWidget(self.rec_btn)
        ctrl.addWidget(InfoIcon("rec"))
        wl.addLayout(ctrl)
        self.waterfall = WaterfallWidget()
        self.waterfall.set_marker(self.s.pitch_hz)
        self.waterfall.set_bandwidth(self.s.bandwidth_hz)
        self.waterfall.set_colormap(self.s.colormap)
        wl.addWidget(self.waterfall, 1)

        # ---- RX pane
        rxpanel = QFrame()
        rxpanel.setObjectName("Panel")
        rl = QVBoxLayout(rxpanel)
        rl.setContentsMargins(8, 6, 8, 6)
        rxbar = QHBoxLayout()
        rxbar.addWidget(QLabel("<b>RX</b>"))
        rxbar.addWidget(InfoIcon("rx_pane"))
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Search / filter decoded text (Ctrl+F)")
        self.find_edit.setClearButtonEnabled(True)
        self.filter_chk = QCheckBox("Filter lines")
        self.clear_btn = QPushButton("Clear")
        self.save_txt = QPushButton("Export .txt")
        self.save_log = QPushButton("Export .log")
        for w, key in ((self.find_edit, "rx_find"), (self.filter_chk, "rx_filter"), (self.clear_btn, None),
                       (self.save_txt, None), (self.save_log, "rx_export")):
            rxbar.addWidget(w)
            if key:
                rxbar.addWidget(InfoIcon(key))
        rl.addLayout(rxbar)
        self.rx = RxPane()
        self.rx_filtered = QPlainTextEdit()
        self.rx_filtered.setReadOnly(True)
        self.rx_filtered.hide()
        self.skim_list = QListWidget()
        self.skim_list.setObjectName("Skimmer")
        self.skim_list.setMaximumWidth(330)
        self.skim_list.setVisible(self.s.skimmer_channels > 0)
        rxs = QHBoxLayout()
        rxs.addWidget(self.rx, 3)
        rxs.addWidget(self.rx_filtered, 3)
        rxs.addWidget(self.skim_list, 1)
        rl.addLayout(rxs, 1)

        # ---- TX + macros + logger
        txpanel = QFrame()
        txpanel.setObjectName("Panel")
        tl = QHBoxLayout(txpanel)
        tl.setContentsMargins(8, 6, 8, 6)
        left = QVBoxLayout()
        txh = QHBoxLayout()
        txh.addWidget(QLabel("<b>TX</b>"))
        txh.addWidget(InfoIcon("tx_log"))
        self.live_chk = QCheckBox("Live type-ahead (send each word)")
        txh.addWidget(self.live_chk)
        txh.addWidget(InfoIcon("live"))
        txh.addStretch(1)
        self.edit_macros_btn = QPushButton("\u270e Edit macros...")
        self.edit_macros_btn.setObjectName("EditMacros")
        self.edit_macros_btn.setToolTip("Change the labels and text of the F1-F12 macro buttons")
        txh.addWidget(self.edit_macros_btn)
        txh.addWidget(InfoIcon("edit_macros"))
        self.tx_state = QLabel("")
        txh.addWidget(self.tx_state)
        left.addLayout(txh)
        self.tx_log = QTextEdit()
        self.tx_log.setObjectName("TxSent")
        self.tx_log.setReadOnly(True)
        self.tx_log.setMaximumHeight(90)
        left.addWidget(self.tx_log)
        self.tx_input = QLineEdit()
        self.tx_input.setObjectName("TxInput")
        self.tx_input.setPlaceholderText("Type text to send and press Enter (ESC aborts)")
        left.addWidget(with_info(self.tx_input, "tx_input"))
        mgrid = QGridLayout()
        self.macro_btns: list[QPushButton] = []
        for i in range(12):
            b = QPushButton()
            b.setObjectName("Macro")
            b.clicked.connect(lambda _=False, n=i: self.send_macro(n))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, n=i: self._macro_menu(n, pos))
            mgrid.addWidget(b, i // 6, i % 6)
            self.macro_btns.append(b)
        mgrid.addWidget(InfoIcon("macros"), 0, 6, 2, 1, Qt.AlignVCenter)
        left.addLayout(mgrid)
        tl.addLayout(left, 3)

        logbox = QGroupBox("QSO Logger (ADIF)")
        lg = QGridLayout(logbox)
        self.log_call = QLineEdit()
        self.log_call.setObjectName("LogCall")
        self.log_rst_s = QLineEdit("599")
        self.log_rst_r = QLineEdit("599")
        self.log_name = QLineEdit()
        self.log_qth = QLineEdit()
        self.log_comment = QLineEdit()
        for e in (self.log_rst_s, self.log_rst_r):
            e.setMaximumWidth(60)
        lg.addWidget(QLabel("Call"), 0, 0)
        lg.addWidget(with_info(self.log_call, "log_call"), 0, 1)
        lg.addWidget(QLabel("RST s/r"), 0, 2)
        rr = QHBoxLayout()
        rr.addWidget(self.log_rst_s)
        rr.addWidget(self.log_rst_r)
        rr.addWidget(InfoIcon("log_rst"))
        lg.addLayout(rr, 0, 3)
        lg.addWidget(QLabel("Name"), 1, 0)
        lg.addWidget(with_info(self.log_name, "log_name"), 1, 1)
        lg.addWidget(QLabel("QTH"), 1, 2)
        lg.addWidget(with_info(self.log_qth, "log_qth"), 1, 3)
        lg.addWidget(QLabel("Note"), 2, 0)
        lg.addWidget(with_info(self.log_comment, "log_note"), 2, 1, 1, 3)
        self.log_btn = QPushButton("Log QSO (Ctrl+L)")
        self.log_btn.setObjectName("Primary")
        self.log_clear = QPushButton("Clear")
        lb = QHBoxLayout()
        lb.addWidget(self.log_btn)
        lb.addWidget(InfoIcon("log_btn"))
        lb.addWidget(self.log_clear)
        lg.addLayout(lb, 3, 0, 1, 4)
        self.log_list = QListWidget()
        self.log_list.setMaximumHeight(70)
        lg.addWidget(self.log_list, 4, 0, 1, 4)
        tl.addWidget(logbox, 2)

        split = QSplitter(Qt.Vertical)
        split.addWidget(wpanel)
        split.addWidget(rxpanel)
        split.addWidget(txpanel)
        split.setSizes([260, 300, 250])
        root.addWidget(split, 1)

        # ---- status bar (footer text anchored bottom-left)
        sb = QStatusBar()
        sb.setSizeGripEnabled(True)
        self.setStatusBar(sb)
        self.footer = QLabel(FOOTER_TEXT)
        self.footer.setObjectName("Footer")
        sb.addWidget(self.footer)            # addWidget = left side
        self.utc_lbl = QLabel()
        self.local_lbl = QLabel()
        self.dev_lbl = QLabel(f"Compute: {self.compute.plan().label}")
        self.dev_lbl.setObjectName("ComputeLabel")
        self.wpm_lbl = QLabel("RX WPM --")
        self.cat_lbl = QLabel("CAT: disconnected")
        for w, key in ((self.utc_lbl, None), (self.local_lbl, "clock"), (self.dev_lbl, "compute"),
                       (self.wpm_lbl, "rx_wpm"), (self.cat_lbl, "cat")):
            sb.addPermanentWidget(w)
            if key:
                sb.addPermanentWidget(InfoIcon(key))
        self._update_macro_labels()
        self._set_badge(False)
        self._update_marker_label()

    # ================================================================ wiring
    def _wire(self) -> None:
        b = self.bridge
        b.text.connect(self._on_text)
        b.waterfall.connect(self._on_waterfall)
        b.wpm.connect(lambda w: self.wpm_lbl.setText(f"RX WPM {w:.0f}"))
        b.level.connect(lambda db: self.level.setValue(int(max(-80, min(0, db)))))
        b.banner.connect(self.show_banner)
        b.skimmer.connect(self._on_skimmer)
        b.device.connect(lambda d: self.dev_lbl.setText(f"Compute: {d}"))
        b.finished.connect(self._on_file_finished)
        rb = self.rbridge
        rb.state.connect(self._on_rig_state)
        rb.error.connect(self._on_rig_error)
        rb.connected.connect(self._on_connected)
        rb.tx_progress.connect(self._on_tx_progress)
        rb.tx_done.connect(self._on_tx_done)

        self.theme_btn.clicked.connect(self.toggle_theme)
        self.settings_btn.clicked.connect(lambda: self.open_settings())
        self.edit_macros_btn.clicked.connect(lambda: self.open_settings(macro_row=0))
        self.help_btn.clicked.connect(self.open_help)
        self.about_btn.clicked.connect(lambda: AboutDialog(self).exec())
        self.update_btn.clicked.connect(lambda: self.open_updates())
        rb.update_info.connect(self._on_update_info)
        self.port_refresh.clicked.connect(lambda: (self._refresh_ports(), self._refresh_audio()))
        self.connect_btn.clicked.connect(self.toggle_connect)
        self.abort_btn.clicked.connect(self.abort_tx)
        self.vfo_a.clicked.connect(lambda: self._select_vfo("A"))
        self.vfo_b.clicked.connect(lambda: self._select_vfo("B"))
        self.freq_edit.returnPressed.connect(self._set_freq_from_edit)
        self.mode_combo.activated.connect(lambda: self._rig_call("set_mode", self.mode_combo.currentText(),
                                                                 self.filter_combo.currentIndex() + 1))
        self.filter_combo.activated.connect(lambda: self._rig_call("set_filter", self.filter_combo.currentIndex() + 1))
        self.wpm_slider.valueChanged.connect(self.wpm_spin.setValue)
        self.wpm_spin.valueChanged.connect(self.wpm_slider.setValue)
        self.wpm_spin.editingFinished.connect(self._wpm_changed)
        self.wpm_slider.sliderReleased.connect(self._wpm_changed)
        self.bkin.activated.connect(lambda: self._rig_call("set_break_in", self.bkin.currentText()))
        self.pitch.editingFinished.connect(lambda: self._rig_call("set_pitch", self.pitch.value()))
        self.tune_btn.clicked.connect(self.start_tune)
        self.swr_btn.clicked.connect(self.start_swr_test)
        rb.swr_sample.connect(self._show_swr)
        rb.test_done.connect(self._on_test_done)
        self.rx_btn.toggled.connect(self.toggle_rx)
        self.autotune_btn.clicked.connect(self.autotune)
        self.bw_combo.currentIndexChanged.connect(self._bw_changed)
        self.model_combo.currentIndexChanged.connect(self._decoder_settings_changed)
        self.nr_chk.toggled.connect(self._decoder_settings_changed)
        self.waterfall.markerChanged.connect(self._marker_changed)
        self.open_wav.clicked.connect(self.decode_wav_file)
        self.rec_btn.toggled.connect(self.toggle_record)
        self.find_edit.textChanged.connect(self._find)
        self.find_edit.returnPressed.connect(self._find_next)
        self.filter_chk.toggled.connect(self._find)
        self.clear_btn.clicked.connect(self._clear_rx)
        self.save_txt.clicked.connect(lambda: self.export_rx(".txt"))
        self.save_log.clicked.connect(lambda: self.export_rx(".log"))
        self.rx.captured.connect(self._capture)
        self.tx_input.returnPressed.connect(self._send_typed)
        self.tx_input.textEdited.connect(self._live_typed)
        self.log_btn.clicked.connect(self.log_qso)
        self.log_clear.clicked.connect(self._clear_logger)

        sc = [("F1", self.open_help), ("Escape", self.abort_tx), ("F9", lambda: self.rx_btn.toggle()),
              ("Ctrl+T", self.autotune), ("Ctrl+L", self.log_qso), ("Ctrl+S", lambda: self.export_rx(".txt")),
              ("Ctrl+F", lambda: self.find_edit.setFocus()), ("Ctrl+,", lambda: self.open_settings()),
              ("Ctrl+D", self.toggle_theme)]
        self.shortcuts = []
        for key, fn in sc:
            s = QShortcut(QKeySequence(key), self)
            s.setContext(Qt.ApplicationShortcut)
            s.activated.connect(fn)
            self.shortcuts.append(s)
        for i in range(12):
            s = QShortcut(QKeySequence(f"Ctrl+F{i + 1}"), self)
            s.setContext(Qt.ApplicationShortcut)
            s.activated.connect(lambda n=i: self.send_macro(n))
            self.shortcuts.append(s)

    # ================================================================ theme & fonts
    def apply_theme(self, name: str) -> None:
        self.s.theme = name if name in themes.PALETTES else "Dark"
        app = QApplication.instance()
        if app:
            app.setStyleSheet(themes.stylesheet(self.s.theme))
        p = themes.palette(self.s.theme)
        self.waterfall.set_theme(p["input"], p["text"], p["accent2"])
        self.theme_btn.setText("☀ Light" if self.s.theme == "Dark" else "☾ Dark")
        conf = self.s.confirmed_color
        if self.s.theme == "Light" and conf.lower() == "#ffd27a":
            conf = "#0d1720"
        if self.s.theme == "Dark" and conf.lower() == "#0d1720":
            conf = "#ffd27a"
        self.rx.set_colors(conf, self.s.tentative_color, p["muted"])
        self._set_badge(bool(self.rig))

    def toggle_theme(self) -> None:
        self.apply_theme("Light" if self.s.theme == "Dark" else "Dark")
        self._save()

    def apply_fonts(self) -> None:
        f = QFont(self.s.rx_font, self.s.font_size)
        f.setStyleHint(QFont.Monospace)
        self.rx.setFont(f)
        self.rx_filtered.setFont(f)
        tf = QFont(self.s.tx_font, max(10, self.s.font_size - 2))
        tf.setStyleHint(QFont.Monospace)
        self.tx_input.setFont(tf)
        self.tx_log.setFont(tf)

    def _set_badge(self, connected: bool) -> None:
        p = themes.palette(self.s.theme)
        if connected:
            self.badge.setText(f"● {self.s.rig} connected")
            self.badge.setStyleSheet(f"background:{p['ok']}; color:#08140c;")
        else:
            self.badge.setText("○ Radio offline")
            self.badge.setStyleSheet(f"background:{p['panel2']}; color:{p['muted']};")

    def show_banner(self, msg: str, ms: int = 12000) -> None:
        self.banner.setText("⚠ " + msg)
        self.banner.show()
        QTimer.singleShot(ms, self.banner.hide)

    # ================================================================ device lists
    def _refresh_ports(self) -> None:
        ports = scan_ports()
        cur = self.s.primary_port
        self.port_combo.clear()
        for p in ports:
            self.port_combo.addItem(p.label(), p.device)
        if cur and self.port_combo.findData(cur) < 0:
            self.port_combo.addItem(cur, cur)
        if not cur and ports:
            cur, key = suggest_ports(ports)
            if not self.s.secondary_port:
                self.s.secondary_port = key
        self.port_combo.setCurrentIndex(max(0, self.port_combo.findData(cur)))

    def _refresh_audio(self) -> None:
        self.audio_combo.clear()
        self.audio_combo.addItem("(system default)", "")
        for d in audio.list_devices(self.s.host_api):
            if d.max_in > 0:
                self.audio_combo.addItem(d.label(), d.label())
        i = self.audio_combo.findData(self.s.input_device)
        if i < 0:
            i = next((k for k in range(self.audio_combo.count())
                      if "usb audio" in self.audio_combo.itemText(k).lower()), 0)
        self.audio_combo.setCurrentIndex(i)

    # ================================================================ rig
    def toggle_connect(self) -> None:
        if self.rig:
            self.disconnect_rig()
            return
        self.s.rig = self.rig_combo.currentData()
        self.s.primary_port = self.port_combo.currentData() or ""
        if not self.s.primary_port:
            QMessageBox.warning(self, "No COM port", "Select the radio's CAT/CI-V COM port first.")
            return
        prof = RIG_PROFILES[self.s.rig]
        civ = self.s.civ_address if prof.family == "icom" else None
        self.connect_btn.setEnabled(False)
        self.cat_lbl.setText("CAT: connecting...")
        s = self.s

        def work():
            return create_rig(s.rig, s.backend, s.primary_port, s.baud, civ, s.keying, s.secondary_port,
                              s.lead_ms, s.tail_ms, s.yaesu_widths)

        fut = self.pool.submit(work)
        fut.add_done_callback(lambda f: self.rbridge.connected.emit(f))

    def _on_connected(self, fut) -> None:
        self.connect_btn.setEnabled(True)
        try:
            self.rig = fut.result()
        except Exception as exc:  # noqa: BLE001
            self.rig = None
            self.cat_lbl.setText("CAT: error")
            self.show_banner(f"Connect failed: {exc}")
            return
        self.connect_btn.setText(tr("disconnect", "Disconnect"))
        self.connect_btn.setObjectName("")
        self.connect_btn.setStyleSheet("")
        self._set_badge(True)
        self.cat_lbl.setText(f"CAT: {self.s.rig} {self.s.primary_port} @ {self.s.baud}")
        self._on_rig_state(self.rig.state)
        self.poll_timer.start(max(200, self.s.poll_ms))
        self._save()

    def disconnect_rig(self) -> None:
        self.poll_timer.stop()
        rig, self.rig = self.rig, None
        if rig:
            self.pool.submit(rig.close)
        self.connect_btn.setText(tr("connect", "Connect"))
        self._set_badge(False)
        self.cat_lbl.setText("CAT: disconnected")

    def _rig_call(self, method: str, *args) -> None:
        if not self.rig:
            return
        drv = self.rig.driver

        def work():
            getattr(drv, method)(*args)
            return drv.state
        fut = self.pool.submit(work)
        fut.add_done_callback(self._rig_result)

    def _rig_result(self, fut) -> None:
        try:
            self.rbridge.state.emit(fut.result())
        except Exception as exc:  # noqa: BLE001
            self.rbridge.error.emit(str(exc))

    def _poll_rig(self) -> None:
        if not self.rig or self.rig.busy() or self.tx_guard.active:
            return
        if self.pool._work_queue.qsize() > 2:   # noqa: SLF001 - don't pile up polls
            return
        fut = self.pool.submit(self.rig.driver.poll)
        fut.add_done_callback(self._rig_result)

    def _on_rig_state(self, st) -> None:
        f = st.freq_a if st.vfo == "A" else st.freq_b
        if f:
            mhz = f // 1_000_000
            khz = (f // 1000) % 1000
            hz = f % 1000
            self.freq.setText(f"{mhz}.{khz:03d}.{hz:03d}")
        self.vfo_a.setChecked(st.vfo == "A")
        self.vfo_b.setChecked(st.vfo == "B")
        if st.mode in ("CW", "CW-R"):
            self.mode_combo.setCurrentText(st.mode)
        self.filter_combo.setCurrentIndex(max(0, min(2, st.filter - 1)))
        if not self.wpm_spin.hasFocus() and not self.wpm_slider.isSliderDown():
            self.wpm_spin.blockSignals(True)
            self.wpm_slider.blockSignals(True)
            self.wpm_spin.setValue(int(st.wpm))
            self.wpm_slider.setValue(int(st.wpm))
            self.wpm_spin.blockSignals(False)
            self.wpm_slider.blockSignals(False)
        if not self.pitch.hasFocus():
            self.pitch.setValue(int(st.pitch))
        self.bkin.setCurrentText(st.break_in)

    def _on_rig_error(self, msg: str) -> None:
        self.cat_lbl.setText("CAT: error")
        self.show_banner(msg, 6000)

    def _select_vfo(self, vfo: str) -> None:
        self._rig_call("select_vfo", vfo)

    def _set_freq_from_edit(self) -> None:
        try:
            khz = float(self.freq_edit.text().replace(",", "."))
        except ValueError:
            return
        vfo = "B" if self.vfo_b.isChecked() else "A"
        self._rig_call("set_freq", int(round(khz * 1000)), vfo)
        self.freq_edit.clear()

    def _wpm_changed(self) -> None:
        self.s.wpm = self.wpm_spin.value()
        self._rig_call("set_wpm", self.s.wpm)

    # ================================================================ TX
    def macro_values(self) -> dict[str, str]:
        s = self.s
        return {"{MYCALL}": s.callsign, "{MYNAME}": s.name, "{MYQTH}": s.qth, "{MYGRID}": s.grid,
                "{HISCALL}": self.log_call.text().strip().upper(), "{RST}": self.log_rst_s.text().strip(),
                "{NAME}": self.log_name.text().strip().upper(), "{QTH}": self.log_qth.text().strip().upper(),
                "{EXCH}": s.exchange, "{RIG}": s.rig_desc}

    def _update_macro_labels(self) -> None:
        for i, b in enumerate(self.macro_btns):
            label, text = self.s.macros[i]
            b.setText(f"F{i + 1} {label}")
            b.setToolTip(f"Ctrl+F{i + 1}: {text}")

    def send_macro(self, n: int) -> None:
        text = expand(self.s.macros[n][1], self.macro_values())
        self.transmit(text)

    def _send_typed(self) -> None:
        text = self.tx_input.text()
        if self.live_chk.isChecked():
            text = text.strip()
        self.tx_input.clear()
        if text.strip():
            self.transmit(text)

    def _live_typed(self, text: str) -> None:
        if self.live_chk.isChecked() and text.endswith(" ") and text.strip():
            self.tx_input.clear()
            self.transmit(text)

    def transmit(self, text: str) -> int | None:
        text = normalise_text(text)
        if not text.strip():
            return None
        if not self.rig:
            self.show_banner("Not connected to a radio - text not sent.", 4000)
            return None
        self.job_seq += 1
        job = self.job_seq
        c = self.tx_log.textCursor()
        c.movePosition(QTextCursor.End)
        if self.tx_log.document().characterCount() > 1:
            c.insertText("\n")
        if self.s.timestamp_tx:
            tfmt = QTextCharFormat()
            tfmt.setForeground(QColor(themes.palette(self.s.theme)["muted"]))
            c.insertText(f"[{self.stamp()}] ", tfmt)
        start = c.position()
        pend = QTextCharFormat()
        pend.setForeground(QColor(themes.palette(self.s.theme)["muted"]))
        c.insertText(text, pend)
        self.tx_jobs[job] = (start, len(text))
        self.tx_log.setTextCursor(c)
        self.tx_state.setText("▶ TX")
        try:
            self.rig.send_cw(text, lambda n, j=job: self.rbridge.tx_progress.emit(j, n),
                             lambda ok, j=job: self.rbridge.tx_done.emit(j, ok))
        except RigError as exc:
            self.show_banner(str(exc))
        return job

    def _on_tx_progress(self, job: int, n: int) -> None:
        if job not in self.tx_jobs:
            return
        start, length = self.tx_jobs[job]
        c = self.tx_log.textCursor()
        c.setPosition(start)
        c.setPosition(start + min(n, length), QTextCursor.KeepAnchor)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(themes.palette(self.s.theme)["accent"]))
        fmt.setFontWeight(QFont.Bold)
        c.mergeCharFormat(fmt)

    def _on_tx_done(self, job: int, ok: bool) -> None:
        if ok and job in self.tx_jobs:
            self._on_tx_progress(job, self.tx_jobs[job][1])
        elif job in self.tx_jobs:
            start, length = self.tx_jobs[job]
            c = self.tx_log.textCursor()
            c.setPosition(start + length)
            c.insertText("  [aborted]")
        self.tx_jobs.pop(job, None)
        if not self.tx_jobs:
            self.tx_state.setText("")

    def abort_tx(self) -> None:
        self.tx_guard.abort.set()            # stops a running TUNE / TEST SWR (unkeys within ~150 ms)
        if self.rig:
            # run outside the rig worker pool so ESC never waits behind queued polls
            threading.Thread(target=self._abort_worker, args=(self.rig,), daemon=True).start()
        self.tx_state.setText("■ ABORTED")
        QTimer.singleShot(2000, lambda: self.tx_state.setText(""))

    def _abort_worker(self, rig) -> None:
        try:
            rig.abort_cw()
            if self.tx_guard.active:
                rig.driver.set_ptt(False)    # belt and braces: drop TX now, test thread also unkeys
        except Exception as exc:  # noqa: BLE001
            self.rbridge.error.emit(f"Abort: {exc}")

    # ================================================================ TUNE / TEST SWR
    def _confirm_tx_test(self, what: str) -> bool:
        if not self.s.confirm_tx_tests:
            return True
        st = self.rig.state
        f = st.freq_a if st.vfo == "A" else st.freq_b
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(what)
        box.setText(f"{what} will TRANSMIT a carrier on {f / 1e6:.3f} MHz.")
        box.setInformativeText(
            "Check that the frequency is clear and you are licensed for it, and put any external "
            "linear amplifier in STANDBY. Press ESC at any time to stop transmitting.")
        chk = QCheckBox("Don't ask again")
        box.setCheckBox(chk)
        box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        ok = box.exec() == QMessageBox.Ok
        if ok and chk.isChecked():
            self.s.confirm_tx_tests = False
            self._save()
        return ok

    def _tx_test_ready(self, what: str) -> bool:
        if not self.rig:
            self.show_banner(f"Connect to the radio before using {what}.", 4000)
            return False
        if self.tx_guard.active or self.rig.busy():
            self.show_banner("The radio is busy transmitting - wait or press ESC.", 4000)
            return False
        return self._confirm_tx_test(what)

    def _set_test_buttons(self, enabled: bool) -> None:
        self.tune_btn.setEnabled(enabled)
        self.swr_btn.setEnabled(enabled)

    def start_tune(self) -> None:
        if not self._tx_test_ready("TUNE"):
            return
        from ..rig.swr import run_tune
        drv = self.rig.driver
        self._set_test_buttons(False)
        self.tx_state.setText("▶ TUNING")
        self.tx_guard.active = True

        def work():
            try:
                msg = run_tune(drv, self.tx_guard)
            except Exception as exc:  # noqa: BLE001
                msg = f"Tune failed: {exc}"
            self.rbridge.test_done.emit("tune", msg)
        self.pool.submit(work)

    def start_swr_test(self) -> None:
        if not self._tx_test_ready("TEST SWR"):
            return
        from ..rig.swr import run_swr_test
        drv = self.rig.driver
        s = self.s
        self._set_test_buttons(False)
        self.swr_lbl.setText("SWR ...")
        self.tx_state.setText(f"▶ SWR TEST {s.swr_test_power_w} W")
        self.tx_guard.active = True

        def work():
            res = run_swr_test(drv, s.swr_test_power_w, s.swr_test_seconds, s.swr_trip, self.tx_guard,
                               self.rbridge.swr_sample.emit)
            self.last_swr = res
            if res.samples and not res.error:
                self.rbridge.swr_sample.emit(res.avg_swr)
            self.rbridge.test_done.emit("swr", res.summary())
        self.pool.submit(work)

    def _show_swr(self, swr: float) -> None:
        p = themes.palette(self.s.theme)
        color = p["ok"] if swr < 1.5 else (p["accent"] if swr < 2.5 else p["danger"])
        self.swr_lbl.setText(f"SWR {swr:.2f}")
        self.swr_lbl.setStyleSheet(f"color:{color}; font-weight:700;")

    def _on_test_done(self, kind: str, msg: str) -> None:
        self._set_test_buttons(True)
        self.tx_state.setText("")
        self.show_banner(msg, 10000)
        if kind == "swr":
            self._poll_rig()

    # ================================================================ RX
    def stamp(self, when: dt.datetime | None = None) -> str:
        """Timestamp for the RX / TX panes in the user's chosen zone and format."""
        return format_timestamp(self.s.timestamp_format, when, self.s.timestamp_zone)

    def _engine_config(self) -> EngineConfig:
        s = self.s
        return EngineConfig(model=self.model_combo.currentData(), marker_hz=self.waterfall.marker,
                            bandwidth_hz=float(self.bw_combo.currentData()), nr_enabled=self.nr_chk.isChecked(),
                            nr_level=s.nr_level / 100.0, nr_to_decoder=s.nr_to_decoder, beam_width=s.beam_width,
                            confidence_threshold=s.confidence_threshold, skimmer_channels=s.skimmer_channels,
                            wabun=s.wabun, initial_wpm=float(self.wpm_spin.value()))

    def _make_engine(self) -> DecodeEngine:
        b = self.bridge
        cb = Callbacks(on_text=b.text.emit, on_waterfall=b.waterfall.emit, on_wpm=b.wpm.emit, on_level=b.level.emit,
                       on_banner=b.banner.emit, on_skimmer=b.skimmer.emit, on_device=b.device.emit,
                       on_finished=b.finished.emit, on_monitor=self._monitor_write, on_record=self._record_write)
        return DecodeEngine(self._engine_config(), self.compute, cb)

    def _monitor_write(self, x: np.ndarray) -> None:
        if self.monitor:
            self.monitor.write(x)

    def _record_write(self, block: np.ndarray, rate: int) -> None:
        if self.recorder:
            self.recorder.write(block)

    def toggle_rx(self, on: bool) -> None:
        if on:
            try:
                if self.engine is None:
                    self.engine = self._make_engine()
                else:
                    self.engine.reconfigure(self._engine_config())
                self.s.input_device = self.audio_combo.currentData() or ""
                dev = audio.find_device(self.s.input_device, True)
                src = audio.LiveInput(dev, self.s.sample_rate)
                if self.s.nr_monitor and self.nr_chk.isChecked():
                    out = audio.find_device(self.s.output_device, False)
                    self.monitor = audio.MonitorOutput(out, 9600)
                self.engine.start(src)
                self._start_transcript()
                self.rx_btn.setText(tr("stop_rx", "Stop RX (F9)"))
            except Exception as exc:  # noqa: BLE001
                self.rx_btn.blockSignals(True)
                self.rx_btn.setChecked(False)
                self.rx_btn.blockSignals(False)
                self.show_banner(f"Audio start failed: {exc}")
        else:
            if self.engine:
                self.engine.stop()
            if self.monitor:
                self.monitor.close()
                self.monitor = None
            self.rx_btn.setText(tr("start_rx", "Start RX (F9)"))

    def decode_wav_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Decode WAV file", self.s.wav_dir, "WAV audio (*.wav)")
        if not path:
            return
        if self.rx_btn.isChecked():
            self.rx_btn.setChecked(False)
        if self.engine is None:
            self.engine = self._make_engine()
        else:
            self.engine.reconfigure(self._engine_config())
        try:
            src = audio.FileInput(Path(path), realtime=True)
        except Exception as exc:  # noqa: BLE001
            self.show_banner(f"Cannot open WAV: {exc}")
            return
        self.engine.start(src)
        self.rx.add("", "", self.stamp() + f" file {Path(path).name}")

    def _on_file_finished(self) -> None:
        self.show_banner("WAV file decoded.", 4000)

    def _decoder_settings_changed(self) -> None:
        self.s.model = self.model_combo.currentData()
        self.s.nr_enabled = self.nr_chk.isChecked()
        if self.engine:
            try:
                self.engine.reconfigure(self._engine_config())
            except Exception as exc:  # noqa: BLE001
                self.show_banner(f"Decoder change failed: {exc}")

    def _marker_changed(self, hz: float) -> None:
        self._update_marker_label()
        if self.engine:
            self.engine.retune(hz, float(self.bw_combo.currentData()))

    def _bw_changed(self) -> None:
        bw = float(self.bw_combo.currentData())
        self.s.bandwidth_hz = int(bw)
        self.waterfall.set_bandwidth(bw)
        if self.engine:
            self.engine.retune(self.waterfall.marker, bw)

    def _update_marker_label(self) -> None:
        self.marker_lbl.setText(f"Marker {self.waterfall.marker:.0f} Hz")

    def autotune(self) -> None:
        if self.engine:
            hz = self.engine.autotune()
            self.waterfall.set_marker(hz)
            self._update_marker_label()

    def _on_waterfall(self, row) -> None:
        if self.engine:
            self.waterfall.set_axis(self.engine.waterfall.band_freqs)
        self.waterfall.add_row(row)

    def _on_skimmer(self, hz: float, text: str) -> None:
        self.skim_list.setVisible(True)
        key = f"{hz:4.0f} Hz"
        for i in range(self.skim_list.count()):
            it = self.skim_list.item(i)
            if it.text().startswith(key):
                it.setText(f"{key}  {text[-40:]}")
                break
        else:
            self.skim_list.addItem(f"{key}  {text[-40:]}")
        if self.engine:
            self.waterfall.set_skim(list(self.engine.skimmers))

    def _on_text(self, upd: DecodeUpdate) -> None:
        now = dt.datetime.now(dt.timezone.utc)
        stamp = None
        if upd.committed.strip():
            if self.last_rx_time is None or (now - self.last_rx_time).total_seconds() > 10:
                stamp = self.stamp(now)
            self.last_rx_time = now
            self._append_transcript(upd.committed, stamp)
        committed = upd.committed
        if stamp is not None:
            committed = committed.lstrip()
        self.rx.add(committed, upd.pending, stamp)
        if upd.snr_db == upd.snr_db:     # not NaN
            self.snr_lbl.setText(f"SNR {upd.snr_db:.0f} dB")
        if upd.committed.strip() or upd.pending.strip():
            self.conf_lbl.setText(f"Conf {upd.confidence * 100:.0f}%")
        if self.filter_chk.isChecked() and upd.committed:
            self._find()

    # ---- transcript / export
    def _start_transcript(self) -> None:
        if not self.s.autosave_transcript:
            self.transcript_file = None
            return
        d = Path(self.s.transcript_dir)
        d.mkdir(parents=True, exist_ok=True)
        self.transcript_file = d / f"MorseMate_RX_{dt.datetime.now(dt.timezone.utc):%Y%m%d}.txt"

    def _append_transcript(self, text: str, stamp: str | None) -> None:
        if not self.transcript_file:
            return
        try:
            with self.transcript_file.open("a", encoding="utf-8") as fh:
                if stamp is not None:
                    fh.write(f"\n[{stamp}] ")
                fh.write(text.lstrip() if stamp is not None else text)
        except OSError:
            pass

    def export_rx(self, ext: str) -> None:
        d = Path(self.s.transcript_dir)
        d.mkdir(parents=True, exist_ok=True)
        default = d / f"MorseMate_RX_{dt.datetime.now(dt.timezone.utc):%Y%m%d_%H%M%S}{ext}"
        path, _ = QFileDialog.getSaveFileName(self, "Export RX text", str(default),
                                              f"{'Text' if ext == '.txt' else 'Log'} (*{ext})")
        if path:
            self.write_export(Path(path), ext)

    def write_export(self, path: Path, ext: str) -> None:
        text = self.rx.confirmed_text()
        if ext == ".log":
            header = (f"# VU3INI MorseMate {VERSION} RX log\n# Station {self.s.callsign}  Rig {self.s.rig}  "
                      f"Freq {self.freq.text()}  Exported {format_timestamp('ISO-8601 date + time')}\n")
            text = header + text
        path.write_text(text + "\n", encoding="utf-8")
        self.show_banner(f"Saved {path.name}", 3000)

    def _clear_rx(self) -> None:
        self.rx.clear()
        self.last_rx_time = None

    def _find(self, *_args) -> None:
        q = self.find_edit.text().strip()
        if self.filter_chk.isChecked() and q:
            lines = [ln for ln in self.rx.confirmed_text().splitlines() if q.upper() in ln.upper()]
            self.rx_filtered.setPlainText("\n".join(lines))
            self.rx.hide()
            self.rx_filtered.show()
        else:
            self.rx_filtered.hide()
            self.rx.show()
        sels = []
        if q:
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(themes.palette(self.s.theme)["accent2"]))
            fmt.setForeground(QColor("#111"))
            doc = self.rx.document()
            cur = QTextCursor(doc)
            while True:
                cur = doc.find(q, cur)
                if cur.isNull():
                    break
                sel = QTextEdit.ExtraSelection()
                sel.cursor = cur
                sel.format = fmt
                sels.append(sel)
        self.rx.setExtraSelections(sels)

    def _find_next(self) -> None:
        q = self.find_edit.text().strip()
        if q and not self.rx.find(q):
            c = self.rx.textCursor()
            c.movePosition(QTextCursor.Start)
            self.rx.setTextCursor(c)
            self.rx.find(q)

    # ---- capture & logging
    def _capture(self, word: str) -> None:
        if word.startswith("CALL:"):
            self.log_call.setText(word[5:].upper())
            return
        if word.startswith("RST:"):
            self.log_rst_r.setText(adif.normalise_rst(word[4:]))
            return
        rst = adif.find_rst(word)
        if rst and len(word) == 3:
            self.log_rst_r.setText(rst)
            return
        calls = adif.find_callsigns(word)
        if calls:
            self.log_call.setText(calls[0])

    def adif_log_path(self) -> Path:
        return Path(self.s.adif_dir) / f"MorseMate_{dt.datetime.now(dt.timezone.utc):%Y%m%d}.adi"

    def log_qso(self) -> None:
        call = self.log_call.text().strip().upper()
        if not call:
            self.show_banner("Enter a callsign to log.", 3000)
            return
        st = self.rig.state if self.rig else None
        freq = (st.freq_a if st and st.vfo == "A" else st.freq_b) if st else 0
        q = adif.Qso(call=call, freq_hz=freq, rst_sent=self.log_rst_s.text().strip() or "599",
                     rst_rcvd=self.log_rst_r.text().strip() or "599", name=self.log_name.text().strip(),
                     qth=self.log_qth.text().strip(), comment=self.log_comment.text().strip(),
                     station_callsign=self.s.callsign, my_gridsquare=self.s.grid)
        adif.AdifLog(self.adif_log_path()).append(q)
        self.log_list.insertItem(0, f"{q.time_on:%H:%M}Z {call} {q.rst_sent}/{q.rst_rcvd} "
                                    f"{freq / 1000 if freq else '':}")
        self.show_banner(f"Logged {call}", 3000)
        self._clear_logger()

    def _clear_logger(self) -> None:
        for e in (self.log_call, self.log_name, self.log_qth, self.log_comment):
            e.clear()
        self.log_rst_s.setText("599")
        self.log_rst_r.setText("599")

    # ---- recording
    def toggle_record(self, on: bool) -> None:
        if on:
            rate = self.engine.source.sample_rate if (self.engine and self.engine.source) else self.s.sample_rate
            path = Path(self.s.wav_dir) / f"MorseMate_{dt.datetime.now(dt.timezone.utc):%Y%m%d_%H%M%S}.wav"
            self.recorder = audio.WavRecorder(path, rate)
            self.rec_btn.setText("■ Stop")
        else:
            if self.recorder:
                self.recorder.close()
                self.show_banner(f"Recording saved: {self.recorder.path.name}", 4000)
            self.recorder = None
            self.rec_btn.setText("● Rec")

    # ================================================================ dialogs
    def open_help(self) -> None:
        if self.help_window is None:
            self.help_window = HelpWindow(self)
        self.help_window.show()
        self.help_window.raise_()
        self.help_window.search.setFocus()

    def _macro_menu(self, n: int, pos) -> None:
        m = QMenu(self)
        m.addAction(f"Send F{n + 1}  (Ctrl+F{n + 1})", lambda: self.send_macro(n))
        m.addAction(f"Edit F{n + 1} macro...", lambda: self.open_settings(macro_row=n))
        m.exec(self.macro_btns[n].mapToGlobal(pos))

    def _preview_values(self) -> dict[str, str]:
        vals = self.macro_values()
        for k, sample in (("{HISCALL}", "W1AW"), ("{RST}", "599"), ("{NAME}", "HIRAM"), ("{QTH}", "NEWINGTON")):
            vals[k] = vals.get(k) or sample
        return vals

    def open_settings(self, macro_row: int | None = None) -> None:
        dlg = SettingsDialog(self.s, self.compute.hw, self, self._preview_values())
        self.settings_dialog = dlg
        if macro_row is not None:
            dlg.select_macro(macro_row)
        if dlg.exec():
            old = self.s
            self.s = dlg.result_settings()
            i18n.load(self.s.language)
            if (old.compute_mode, old.cuda_device, old.cpu_threads, old.oom_fallback) != \
                    (self.s.compute_mode, self.s.cuda_device, self.s.cpu_threads, self.s.oom_fallback):
                self.compute = ComputeManager(self.s.compute_mode, self.s.cuda_device, self.s.cpu_threads,
                                              self.s.oom_fallback, self.compute.hw)
                if self.engine:
                    was = self.engine.running
                    self.engine.stop()
                    self.engine = None
                    if was:
                        self.rx_btn.setChecked(False)
                        self.rx_btn.setChecked(True)
                self.dev_lbl.setText(f"Compute: {self.compute.plan(self.s.skimmer_channels > 0).label}")
            self.rig_combo.setCurrentIndex(max(0, self.rig_combo.findData(self.s.rig)))
            self.model_combo.setCurrentIndex(max(0, self.model_combo.findData(self.s.model)))
            self.nr_chk.setChecked(self.s.nr_enabled)
            self.bw_combo.setCurrentIndex(max(0, self.bw_combo.findData(self.s.bandwidth_hz)))
            self.waterfall.set_colormap(self.s.colormap)
            self.skim_list.setVisible(self.s.skimmer_channels > 0)
            self._update_macro_labels()
            self.apply_theme(self.s.theme)
            self.apply_fonts()
            self._refresh_ports()
            self._refresh_audio()
            if self.engine:
                self.engine.reconfigure(self._engine_config())
            self._save()

    # ================================================================ updates
    def startup_update_check(self, force: bool = False) -> None:
        """Background check at most once a day (Settings > Audio & Decoder > Software update)."""
        from .update_dialog import needs_daily_check
        s = self.s
        if s.offline_lock or not s.check_updates_startup:
            return
        if not force and not needs_daily_check(s.last_update_check):
            return
        from .. import updater

        def work():
            info = updater.check_software(s.update_repo, s.offline_lock)
            self.rbridge.update_info.emit(info)
        threading.Thread(target=work, daemon=True).start()

    def _on_update_info(self, info) -> None:
        if info.error:
            return
        self.s.last_update_check = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        self._save()
        if info.available and info.latest != self.s.skipped_version:
            self.pending_update = info
            self.update_btn.setText(f"\u21e9 Update {info.latest}")
            self.update_btn.setObjectName("Primary")
            self.update_btn.setStyle(self.update_btn.style())
            self.show_banner(f"MorseMate {info.latest} is available - click 'Update {info.latest}' to install.",
                             15000)

    def open_updates(self) -> None:
        from .update_dialog import UpdateDialog
        dlg = UpdateDialog(self.s.update_repo, self.s.offline_lock, self, self.pending_update)
        self.update_dialog = dlg
        dlg.exec()
        if dlg.skip_requested and dlg.info:
            self.s.skipped_version = dlg.info.latest
            self.update_btn.setText("\u21e9 Updates")
            self.update_btn.setObjectName("")
            self.update_btn.setStyle(self.update_btn.style())
            self._save()

    # ================================================================ misc
    def _tick(self) -> None:
        now = dt.datetime.now(dt.timezone.utc)
        self.utc_lbl.setText(f"UTC {now:%H:%M:%S}")
        zone = self.s.timestamp_zone
        if zone.upper() == "UTC":
            self.local_lbl.setText(f"Local {now.astimezone():%H:%M:%S}")
        else:
            self.local_lbl.setText(f"{timefmt.short_name(zone, now)} {timefmt.localize(zone, now):%H:%M:%S}")
        self.local_lbl.setToolTip(f"Timestamp zone: {timefmt.label(zone, now)} (Settings > Storage)")

    def _save(self) -> None:
        self.s.window_geometry = bytes(self.saveGeometry()).hex()
        self.s.rig = self.rig_combo.currentData()
        self.s.input_device = self.audio_combo.currentData() or ""
        self.s.pitch_hz = int(self.waterfall.marker)
        self.s.wpm = self.wpm_spin.value()
        self.s.break_in = self.bkin.currentText()
        try:
            save_settings(self.s)
        except OSError as exc:
            log.warning("cannot save settings: %s", exc)

    def closeEvent(self, e) -> None:  # noqa: N802
        self._save()
        if self.engine:
            self.engine.stop()
        if self.recorder:
            self.recorder.close()
        if self.monitor:
            self.monitor.close()
        if self.rig:
            try:
                self.rig.abort_cw()
            except Exception:  # noqa: BLE001
                pass
            self.rig.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
        super().closeEvent(e)
