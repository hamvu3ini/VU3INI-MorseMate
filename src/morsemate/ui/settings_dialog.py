"""Settings / Preferences dialog covering every customisable option."""
from __future__ import annotations

import copy
import json
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QCompleter, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import audio, i18n, timefmt, updater
from ..compute import MODES, HardwareInfo
from ..config import COLOR_MAPS, DEFAULT_MACROS, MODEL_CHOICES, TIMESTAMP_FORMATS, Settings
from ..macros import TAGS, expand
from ..rig.base import RIG_PROFILES
from ..rig.ports import scan_ports
from ..rig.yaesu import WIDTH_HZ
from .info import decorate_form

BAUDS = (4800, 9600, 19200, 38400, 57600, 115200)
KEYING = ("Native CAT/CI-V Text", "DTR", "RTS")
BACKENDS = ("Native (pyserial)", "Hamlib rigctld")


def _combo(items, current) -> QComboBox:
    c = QComboBox()
    for it in items:
        c.addItem(str(it), it)
    i = c.findData(current)
    if i < 0 and current not in (None, ""):
        c.addItem(str(current), current)
        i = c.count() - 1
    c.setCurrentIndex(max(0, i))
    return c


def _spin(lo, hi, val, suffix="") -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(int(val))
    if suffix:
        s.setSuffix(suffix)
    return s


class SettingsDialog(QDialog):
    updateResult = Signal(str)

    def __init__(self, settings: Settings, hardware: HardwareInfo | None = None, parent=None,
                 preview_values: dict[str, str] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings - VU3INI MorseMate")
        self.resize(1000, 700)
        self.s = copy.deepcopy(settings)
        self.hw = hardware
        self.preview_values = preview_values or {"{HISCALL}": "W1AW", "{RST}": "599", "{NAME}": "HIRAM",
                                                 "{QTH}": "NEWINGTON"}
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._radio_tab()
        self._audio_tab()
        self._compute_tab()
        self._station_tab()
        self._appearance_tab()
        self._storage_tab()
        self._macros_tab()
        self._decorate()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self._defaults)
        lay.addWidget(bb)
        self.updateResult.connect(self._show_update)

    def _decorate(self) -> None:
        """(i) icon on every Settings row (see ui/info.py for the texts)."""
        for i in range(self.tabs.count()):
            lay = self.tabs.widget(i).layout()
            if isinstance(lay, QFormLayout):
                decorate_form(lay)

    # ------------------------------------------------------------------ tabs
    def _page(self, title: str) -> QFormLayout:
        w = QWidget()
        f = QFormLayout(w)
        f.setLabelAlignment(Qt.AlignRight)
        self.tabs.addTab(w, title)
        return f

    def _radio_tab(self) -> None:
        f = self._page("Radio && CAT/CI-V")
        s = self.s
        self.rig = _combo(list(RIG_PROFILES), s.rig)
        self.rig.currentIndexChanged.connect(self._rig_changed)
        self.backend = _combo(BACKENDS, s.backend)
        self.civ = QLineEdit(f"0x{s.civ_address:02X}")
        self.civ.setToolTip("CI-V address in hex: 0x94 IC-7300, 0xB6 IC-7300MK2, or custom")
        self.baud = _combo(BAUDS, s.baud)
        self.keying = _combo(KEYING, s.keying)
        ports = [p.device for p in scan_ports()]
        self.primary = _combo([""] + ports, s.primary_port)
        self.primary.setEditable(True)
        self.secondary = _combo([""] + ports, s.secondary_port)
        self.secondary.setEditable(True)
        self.lead = _spin(0, 500, s.lead_ms, " ms")
        self.tail = _spin(0, 2000, s.tail_ms, " ms")
        self.poll = _spin(200, 5000, s.poll_ms, " ms")
        self.swr_pwr = _spin(5, 50, s.swr_test_power_w, " W")
        self.swr_pwr.setToolTip("RF power used by TEST SWR (restored afterwards)")
        self.swr_secs = QDoubleSpinBox()
        self.swr_secs.setRange(1.0, 10.0)
        self.swr_secs.setSingleStep(0.5)
        self.swr_secs.setSuffix(" s")
        self.swr_secs.setValue(float(s.swr_test_seconds))
        self.swr_trip = QDoubleSpinBox()
        self.swr_trip.setRange(1.5, 5.0)
        self.swr_trip.setSingleStep(0.1)
        self.swr_trip.setPrefix("stop above ")
        self.swr_trip.setSuffix(" : 1")
        self.swr_trip.setValue(float(s.swr_trip))
        self.confirm_tx = QCheckBox("Ask for confirmation before TUNE / TEST SWR transmit")
        self.confirm_tx.setChecked(s.confirm_tx_tests)
        widths = [(f"{i:02d} = {hz} Hz", i) for i, hz in WIDTH_HZ.items()]
        self.yf = []
        for n, cur in ((1, s.yaesu_fil1), (2, s.yaesu_fil2), (3, s.yaesu_fil3)):
            c = QComboBox()
            for lbl, i in widths:
                c.addItem(lbl, i)
            c.setCurrentIndex(max(0, c.findData(cur)))
            self.yf.append(c)
        f.addRow("Transceiver profile:", self.rig)
        f.addRow("Control backend:", self.backend)
        f.addRow("CI-V address (Icom):", self.civ)
        f.addRow("Baud rate:", self.baud)
        f.addRow("Keying method:", self.keying)
        f.addRow("Primary COM port (CAT/CI-V):", self.primary)
        f.addRow("Secondary COM port (DTR/RTS):", self.secondary)
        f.addRow("PTT/keying lead delay:", self.lead)
        f.addRow("PTT/keying tail delay:", self.tail)
        f.addRow("Radio poll interval:", self.poll)
        f.addRow("TEST SWR power:", self.swr_pwr)
        f.addRow("TEST SWR duration:", self.swr_secs)
        f.addRow("TEST SWR safety limit:", self.swr_trip)
        f.addRow("", self.confirm_tx)
        f.addRow("Yaesu FIL1 width:", self.yf[0])
        f.addRow("Yaesu FIL2 width:", self.yf[1])
        f.addRow("Yaesu FIL3 width:", self.yf[2])
        self.rig_note = QLabel()
        self.rig_note.setWordWrap(True)
        self.rig_note.setObjectName("Subtle")
        f.addRow("", self.rig_note)
        self._rig_changed(set_defaults=False)

    def _rig_changed(self, *_args, set_defaults: bool = True) -> None:
        prof = RIG_PROFILES[self.rig.currentData()]
        self.rig_note.setText(prof.notes + (f"  |  Default CI-V 0x{prof.civ_address:02X}" if prof.family == "icom" else
                                            f"  |  {prof.stop_bits} stop bit(s)"))
        self.civ.setEnabled(prof.family == "icom")
        for c in self.yf:
            c.setEnabled(prof.family == "yaesu")
        if set_defaults:
            if prof.family == "icom":
                self.civ.setText(f"0x{prof.civ_address:02X}")
            i = self.baud.findData(prof.default_baud)
            if i >= 0:
                self.baud.setCurrentIndex(i)

    def _audio_tab(self) -> None:
        f = self._page("Audio && Decoder")
        s = self.s
        self.hostapi = _combo(audio.host_apis() or list(audio.HOST_APIS), s.host_api)
        self.hostapi.currentIndexChanged.connect(self._fill_devices)
        self.indev = QComboBox()
        self.outdev = QComboBox()
        self._fill_devices()
        self.rate = _combo((8000, 11025, 12000, 16000, 22050, 24000, 44100, 48000, 96000), s.sample_rate)
        self.model = _combo(MODEL_CHOICES, s.model)
        self.pitch = _spin(400, 900, s.pitch_hz, " Hz")
        self.bw = _spin(100, 800, s.bandwidth_hz, " Hz")
        self.bw.setSingleStep(50)
        self.nr = QCheckBox("Enable neural noise reduction (HamNoise CW)")
        self.nr.setChecked(s.nr_enabled)
        self.nr_level = _spin(0, 100, s.nr_level, " %")
        self.nr_dec = QCheckBox("Feed noise-reduced audio to the decoder")
        self.nr_dec.setChecked(s.nr_to_decoder)
        self.nr_mon = QCheckBox("Play noise-reduced audio on the output device")
        self.nr_mon.setChecked(s.nr_monitor)
        self.conf = QDoubleSpinBox()
        self.conf.setRange(0, 0.99)
        self.conf.setSingleStep(0.05)
        self.conf.setValue(s.confidence_threshold)
        self.conf.setToolTip("Confirmed characters below this mean probability are shown as '_' (0 = off)")
        self.beam = _spin(0, 32, s.beam_width)
        self.beam.setToolTip("0 = greedy CTC; >0 = prefix beam search width for tentative text")
        self.skim = _spin(0, 6, s.skimmer_channels)
        self.skim.setToolTip("Extra channels decoded with the narrow model on CPU (Hybrid mode)")
        self.offline = QCheckBox("Offline mode lock (never use the network)")
        self.offline.setChecked(s.offline_lock)
        self.check_btn = QPushButton("Check for model updates now")
        self.check_btn.clicked.connect(self._check_updates)
        self.dl = QCheckBox("Download newer models")
        self.upd_label = QLabel("")
        self.upd_label.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.check_btn)
        row.addWidget(self.dl)
        row.addStretch(1)
        f.addRow("Audio API:", self.hostapi)
        f.addRow("Input device (radio RX audio):", self.indev)
        f.addRow("Output device (monitor):", self.outdev)
        f.addRow("Sample rate:", self.rate)
        f.addRow("Decoder model:", self.model)
        f.addRow("Pitch centre:", self.pitch)
        f.addRow("Decode bandwidth:", self.bw)
        f.addRow("", self.nr)
        f.addRow("Noise reduction level:", self.nr_level)
        f.addRow("", self.nr_dec)
        f.addRow("", self.nr_mon)
        f.addRow("Confidence threshold:", self.conf)
        f.addRow("CTC beam width:", self.beam)
        f.addRow("Skimmer channels:", self.skim)
        f.addRow("", self.offline)
        f.addRow("Online updates:", row)
        sw = QHBoxLayout()
        self.sw_check_btn = QPushButton("Check for MorseMate updates now...")
        self.sw_check_btn.clicked.connect(self._software_update)
        sw.addWidget(self.sw_check_btn)
        sw.addStretch(1)
        f.addRow("Software update:", sw)
        self.auto_update = QCheckBox("Check for MorseMate updates at startup")
        self.auto_update.setChecked(s.check_updates_startup)
        f.addRow("", self.auto_update)
        f.addRow("", self.upd_label)

    def _fill_devices(self) -> None:
        api = self.hostapi.currentData()
        devs = audio.list_devices(api)
        for combo, want_in, cur in ((self.indev, True, self.s.input_device), (self.outdev, False, self.s.output_device)):
            combo.clear()
            combo.addItem("(system default)", "")
            for d in devs:
                if (d.max_in if want_in else d.max_out) > 0:
                    combo.addItem(d.label(), d.label())
            i = combo.findData(cur)
            combo.setCurrentIndex(max(0, i))

    def _software_update(self) -> None:
        from .update_dialog import UpdateDialog
        UpdateDialog(self.s.update_repo, self.offline.isChecked(), self).exec()

    def _check_updates(self) -> None:
        self.upd_label.setText("Checking...")
        offline = self.offline.isChecked()
        dl = self.dl.isChecked()

        def work():
            res = updater.check(offline, dl)
            self.updateResult.emit(res.message)
        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, msg: str) -> None:
        self.upd_label.setText(msg)

    def _compute_tab(self) -> None:
        f = self._page("Compute Hardware")
        s = self.s
        self.cmode = _combo(MODES, s.compute_mode)
        self.cuda = _spin(0, 7, s.cuda_device)
        self.threads = _spin(0, 64, s.cpu_threads)
        self.threads.setSpecialValueText("Automatic")
        self.oom = QCheckBox("Automatic CUDA out-of-memory fallback to CPU")
        self.oom.setChecked(s.oom_fallback)
        f.addRow("Compute mode:", self.cmode)
        f.addRow("CUDA device index:", self.cuda)
        f.addRow("CPU worker threads:", self.threads)
        f.addRow("", self.oom)
        hw = QLabel(self.hw.summary() if self.hw else "")
        hw.setWordWrap(True)
        hw.setObjectName("Subtle")
        f.addRow("Detected:", hw)

    def _station_tab(self) -> None:
        f = self._page("Station && Language")
        s = self.s
        self.call = QLineEdit(s.callsign)
        self.name = QLineEdit(s.name)
        self.grid = QLineEdit(s.grid)
        self.qth = QLineEdit(s.qth)
        self.exch = QLineEdit(s.exchange)
        self.rigdesc = QLineEdit(s.rig_desc)
        langs = i18n.available_languages()
        self.lang = QComboBox()
        for code, name in langs.items():
            self.lang.addItem(f"{name} ({code})", code)
        self.lang.setCurrentIndex(max(0, self.lang.findData(s.language)))
        self.prosign = QCheckBox("Show prosigns as <AR> <SK> <BT> <KN>")
        self.prosign.setChecked(s.show_prosigns)
        self.wabun = QCheckBox("Wabun (Japanese kana) display in DSP decoder")
        self.wabun.setChecked(s.wabun)
        for lbl, w in (("Operator callsign:", self.call), ("Name:", self.name), ("Grid square:", self.grid),
                       ("QTH:", self.qth), ("Contest exchange:", self.exch), ("Rig description:", self.rigdesc),
                       ("UI language:", self.lang)):
            f.addRow(lbl, w)
        f.addRow("", self.prosign)
        f.addRow("", self.wabun)
        note = QLabel("Add languages by placing <code>xx.json</code> locale files in "
                      "%APPDATA%\\VU3INI MorseMate\\locales (copy en.json as a template).")
        note.setWordWrap(True)
        note.setObjectName("Subtle")
        f.addRow("", note)

    def _color_button(self, color: str) -> QPushButton:
        b = QPushButton(color)
        b.setStyleSheet(f"background:{color}; color:#111;")

        def pick():
            c = QColorDialog.getColor(QColor(b.text()), self)
            if c.isValid():
                b.setText(c.name())
                b.setStyleSheet(f"background:{c.name()}; color:#111;")
        b.clicked.connect(pick)
        return b

    def _appearance_tab(self) -> None:
        f = self._page("Appearance && Fonts")
        s = self.s
        self.theme = _combo(("Dark", "Light"), s.theme)
        self.rxfont = QFontComboBox()
        self.rxfont.setCurrentFont(QFont(s.rx_font))
        self.txfont = QFontComboBox()
        self.txfont.setCurrentFont(QFont(s.tx_font))
        self.fsize = _spin(10, 28, s.font_size, " pt")
        self.tent = self._color_button(s.tentative_color)
        self.confc = self._color_button(s.confirmed_color)
        self.cmap = _combo(COLOR_MAPS, s.colormap)
        f.addRow("Theme:", self.theme)
        f.addRow("RX terminal font:", self.rxfont)
        f.addRow("TX terminal font:", self.txfont)
        f.addRow("Font size:", self.fsize)
        f.addRow("Tentative text colour:", self.tent)
        f.addRow("Confirmed text colour:", self.confc)
        f.addRow("Waterfall colour map:", self.cmap)

    def _dir_row(self, value: str) -> tuple[QWidget, QLineEdit]:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        e = QLineEdit(value)
        b = QPushButton("Browse...")

        def pick():
            d = QFileDialog.getExistingDirectory(self, "Choose folder", e.text())
            if d:
                e.setText(d)
        b.clicked.connect(pick)
        h.addWidget(e, 1)
        h.addWidget(b)
        return w, e

    def _storage_tab(self) -> None:
        f = self._page("Storage, Logging && Time")
        s = self.s
        w1, self.adif_dir = self._dir_row(s.adif_dir)
        w2, self.tr_dir = self._dir_row(s.transcript_dir)
        w3, self.wav_dir = self._dir_row(s.wav_dir)
        self.tz = QComboBox()
        self.tz.setObjectName("TimeZone")
        self.tz.setEditable(True)
        self.tz.setInsertPolicy(QComboBox.NoInsert)
        for zone in timefmt.all_zones():
            self.tz.addItem(timefmt.label(zone), zone)
        i = self.tz.findData(s.timestamp_zone)
        if i < 0:
            self.tz.addItem(timefmt.label(s.timestamp_zone), s.timestamp_zone)
            i = self.tz.count() - 1
        self.tz.setCurrentIndex(i)
        comp = QCompleter(self.tz.model(), self.tz)
        comp.setFilterMode(Qt.MatchContains)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setCompletionMode(QCompleter.PopupCompletion)
        self.tz.setCompleter(comp)
        self.tz.lineEdit().setPlaceholderText("Type a city, e.g. Kolkata")
        self.tsfmt = _combo(TIMESTAMP_FORMATS, s.timestamp_format)
        self.ts_preview = QLabel()
        self.ts_preview.setObjectName("Subtle")
        self.ts_tx = QCheckBox("Timestamp transmitted text in the TX window too")
        self.ts_tx.setChecked(s.timestamp_tx)
        self.tz.currentIndexChanged.connect(self._ts_preview)
        self.tsfmt.currentIndexChanged.connect(self._ts_preview)
        self.autosave = QCheckBox("Auto-save session transcript")
        self.autosave.setChecked(s.autosave_transcript)
        f.addRow("ADIF logs folder:", w1)
        f.addRow("RX transcripts folder:", w2)
        f.addRow("WAV recordings folder:", w3)
        f.addRow("Timestamp time zone:", self.tz)
        f.addRow("Timestamp format:", self.tsfmt)
        f.addRow("Preview:", self.ts_preview)
        f.addRow("", self.ts_tx)
        f.addRow("", self.autosave)
        self._ts_preview()

    def _zone(self) -> str:
        """Zone from the picker; also accepts text typed as 'Asia/Kolkata' or 'UTC+05:30'."""
        data = self.tz.currentData()
        typed = self.tz.currentText().strip()
        if data and self.tz.itemText(self.tz.currentIndex()) == typed:
            return data
        for i in range(self.tz.count()):
            if typed.lower() in (self.tz.itemData(i).lower(), self.tz.itemText(i).lower()):
                return self.tz.itemData(i)
        if timefmt.resolve(typed) is not None and typed and (typed.upper().startswith("UTC") or "/" in typed):
            return typed
        return data or "UTC"

    def _ts_preview(self, *_args) -> None:
        zone = self._zone()
        self.ts_preview.setText(f"[{timefmt.format_timestamp(self.tsfmt.currentData(), zone)}]  CQ CQ DE "
                                f"{self.s.callsign or 'VU3INI'}   (ADIF log times always stay in UTC)")

    # ------------------------------------------------------------------ macros
    def _macros_tab(self) -> None:
        w = QWidget()
        v = QVBoxLayout(w)
        intro = QLabel("Edit the F1-F12 macro buttons. Select a row, change its label and text below, and click OK "
                       "to save. Click a tag button to insert it where the cursor is.")
        intro.setWordWrap(True)
        intro.setObjectName("Subtle")
        v.addWidget(intro)
        self.macro_table = QTableWidget(12, 2)
        self.macro_table.setObjectName("MacroTable")
        self.macro_table.setHorizontalHeaderLabels(["Button label", "Text sent"])
        self.macro_table.setVerticalHeaderLabels([f"F{i + 1}" for i in range(12)])
        self.macro_table.horizontalHeader().setStretchLastSection(True)
        self.macro_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.macro_table.setSelectionMode(QTableWidget.SingleSelection)
        for r, (label, text) in enumerate(self.s.macros):
            self.macro_table.setItem(r, 0, QTableWidgetItem(label))
            self.macro_table.setItem(r, 1, QTableWidgetItem(text))
        self.macro_table.setColumnWidth(0, 120)
        v.addWidget(self.macro_table, 1)

        box = QGroupBox("Selected macro")
        g = QGridLayout(box)
        self.macro_key = QLabel("F1")
        self.macro_key.setStyleSheet("font-weight:700;")
        self.macro_label = QLineEdit()
        self.macro_label.setObjectName("MacroLabelEdit")
        self.macro_label.setMaxLength(14)
        self.macro_label.setPlaceholderText("Button label (max 14 characters)")
        self.macro_text = QPlainTextEdit()
        self.macro_text.setObjectName("MacroTextEdit")
        self.macro_text.setMaximumHeight(70)
        self.macro_text.setPlaceholderText("Text to send, e.g. CQ CQ DE {MYCALL} {MYCALL} K")
        g.addWidget(self.macro_key, 0, 0)
        g.addWidget(self.macro_label, 0, 1)
        g.addWidget(self.macro_text, 1, 0, 1, 2)
        tags = QHBoxLayout()
        tags.setSpacing(3)
        for tag, desc in list(TAGS.items()) + [("<AR>", "End of message (+)"), ("<SK>", "End of contact"),
                                                ("<BT>", "Break / pause (=)"), ("<KN>", "Go ahead, named station only")]:
            b = QPushButton(tag)
            b.setObjectName("TagButton")
            b.setToolTip(desc)
            b.setStyleSheet("padding:2px 5px; font-size:8pt;")
            b.clicked.connect(lambda _=False, t=tag: self._insert_tag(t))
            tags.addWidget(b)
        tags.addStretch(1)
        g.addLayout(tags, 2, 0, 1, 2)
        self.macro_preview = QLabel()
        self.macro_preview.setObjectName("MacroPreview")
        self.macro_preview.setWordWrap(True)
        g.addWidget(QLabel("Sends:"), 3, 0)
        g.addWidget(self.macro_preview, 3, 1)
        row = QHBoxLayout()
        self.macro_reset = QPushButton("Reset this macro")
        self.macro_reset_all = QPushButton("Reset all 12 to defaults")
        self.macro_export = QPushButton("Export...")
        self.macro_import = QPushButton("Import...")
        for b in (self.macro_reset, self.macro_reset_all, self.macro_export, self.macro_import):
            row.addWidget(b)
        row.addStretch(1)
        g.addLayout(row, 4, 0, 1, 2)
        v.addWidget(box)
        self.tabs.addTab(w, "Macros (F1-F12)")
        self._macro_loading = False
        self.macro_table.currentCellChanged.connect(lambda r, *_: self._load_macro(r))
        self.macro_label.textEdited.connect(self._store_macro)
        self.macro_text.textChanged.connect(self._store_macro)
        self.macro_table.itemChanged.connect(lambda *_: self._load_macro(self.macro_table.currentRow(), True))
        self.macro_reset.clicked.connect(self._reset_macro)
        self.macro_reset_all.clicked.connect(self._reset_all_macros)
        self.macro_export.clicked.connect(self._export_macros)
        self.macro_import.clicked.connect(self._import_macros)
        self.macro_table.setCurrentCell(0, 1)
        self._load_macro(0)

    def select_macro(self, row: int) -> None:
        """Open the Macros tab with row ``row`` (0 = F1) selected and ready to edit."""
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i).startswith("Macros"):
                self.tabs.setCurrentIndex(i)
        self.macro_table.setCurrentCell(max(0, min(11, row)), 1)
        self._load_macro(row)
        self.macro_text.setFocus()

    def _load_macro(self, row: int, keep_cursor: bool = False) -> None:
        if row < 0 or self._macro_loading:
            return
        self._macro_loading = True
        lab = self.macro_table.item(row, 0)
        txt = self.macro_table.item(row, 1)
        self.macro_key.setText(f"F{row + 1}")
        self.macro_label.setText(lab.text() if lab else "")
        if not keep_cursor or self.macro_text.toPlainText() != (txt.text() if txt else ""):
            self.macro_text.setPlainText(txt.text() if txt else "")
            self.macro_text.moveCursor(QTextCursor.End)
        self._macro_loading = False
        self._update_macro_preview()

    def _store_macro(self) -> None:
        if self._macro_loading:
            return
        row = self.macro_table.currentRow()
        if row < 0:
            return
        self._macro_loading = True
        text = " ".join(self.macro_text.toPlainText().split())
        self.macro_table.setItem(row, 0, QTableWidgetItem(self.macro_label.text()))
        self.macro_table.setItem(row, 1, QTableWidgetItem(text))
        self._macro_loading = False
        self._update_macro_preview()

    def _update_macro_preview(self) -> None:
        from ..morse import normalise_text
        vals = dict(self.preview_values)
        st = self.s
        for tag, value in (("{MYCALL}", st.callsign), ("{MYNAME}", st.name), ("{MYQTH}", st.qth),
                           ("{MYGRID}", st.grid), ("{EXCH}", st.exchange), ("{RIG}", st.rig_desc)):
            vals.setdefault(tag, value)
        out = normalise_text(expand(self.macro_text.toPlainText(), vals))
        self.macro_preview.setText(out or "(nothing)")

    def _insert_tag(self, tag: str) -> None:
        cur = self.macro_text.textCursor()
        text = self.macro_text.toPlainText()
        before = text[cur.position() - 1:cur.position()] if cur.position() else ""
        after = text[cur.position():cur.position() + 1]
        cur.insertText(("" if before in ("", " ") else " ") + tag + ("" if after == " " else " "))
        self.macro_text.setTextCursor(cur)
        self.macro_text.setFocus()

    def _reset_macro(self) -> None:
        row = max(0, self.macro_table.currentRow())
        label, text = DEFAULT_MACROS[row]
        self.macro_table.setItem(row, 0, QTableWidgetItem(label))
        self.macro_table.setItem(row, 1, QTableWidgetItem(text))
        self._load_macro(row)

    def _reset_all_macros(self) -> None:
        if QMessageBox.question(self, "Reset macros", "Replace all 12 macros with the defaults?") != QMessageBox.Yes:
            return
        for r, (label, text) in enumerate(DEFAULT_MACROS):
            self.macro_table.setItem(r, 0, QTableWidgetItem(label))
            self.macro_table.setItem(r, 1, QTableWidgetItem(text))
        self._load_macro(max(0, self.macro_table.currentRow()))

    def _macro_list(self) -> list[list[str]]:
        out = []
        for r in range(12):
            lab = self.macro_table.item(r, 0)
            txt = self.macro_table.item(r, 1)
            out.append([lab.text() if lab and lab.text().strip() else f"F{r + 1}", txt.text() if txt else ""])
        return out

    def _export_macros(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export macros", "MorseMate_macros.json", "Macros (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self._macro_list(), fh, indent=2)

    def _import_macros(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import macros", "", "Macros (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            assert isinstance(data, list) and len(data) == 12 and all(len(m) == 2 for m in data)
        except Exception:  # noqa: BLE001
            QMessageBox.warning(self, "Import macros", "That file is not a MorseMate macro file (12 macros).")
            return
        for r, (label, text) in enumerate(data):
            self.macro_table.setItem(r, 0, QTableWidgetItem(str(label)))
            self.macro_table.setItem(r, 1, QTableWidgetItem(str(text)))
        self._load_macro(max(0, self.macro_table.currentRow()))

    # ------------------------------------------------------------------ result
    def _defaults(self) -> None:
        self.s = Settings()
        # rebuild UI with defaults
        idx = self.tabs.currentIndex()
        self.tabs.clear()
        self._radio_tab()
        self._audio_tab()
        self._compute_tab()
        self._station_tab()
        self._appearance_tab()
        self._storage_tab()
        self._macros_tab()
        self._decorate()
        self.tabs.setCurrentIndex(idx)

    def result_settings(self) -> Settings:
        s = self.s
        s.rig = self.rig.currentData()
        s.backend = self.backend.currentData()
        try:
            s.civ_address = int(self.civ.text().strip(), 16)
        except ValueError:
            s.civ_address = RIG_PROFILES[s.rig].civ_address
        s.baud = int(self.baud.currentData())
        s.keying = self.keying.currentData()
        s.primary_port = self.primary.currentText().strip()
        s.secondary_port = self.secondary.currentText().strip()
        s.lead_ms, s.tail_ms, s.poll_ms = self.lead.value(), self.tail.value(), self.poll.value()
        s.swr_test_power_w = self.swr_pwr.value()
        s.swr_test_seconds = round(self.swr_secs.value(), 1)
        s.swr_trip = round(self.swr_trip.value(), 1)
        s.confirm_tx_tests = self.confirm_tx.isChecked()
        s.yaesu_fil1, s.yaesu_fil2, s.yaesu_fil3 = (c.currentData() for c in self.yf)
        s.host_api = self.hostapi.currentData()
        s.input_device = self.indev.currentData() or ""
        s.output_device = self.outdev.currentData() or ""
        s.sample_rate = int(self.rate.currentData())
        s.model = self.model.currentData()
        s.pitch_hz, s.bandwidth_hz = self.pitch.value(), self.bw.value()
        s.nr_enabled, s.nr_level = self.nr.isChecked(), self.nr_level.value()
        s.nr_to_decoder, s.nr_monitor = self.nr_dec.isChecked(), self.nr_mon.isChecked()
        s.confidence_threshold = round(self.conf.value(), 2)
        s.beam_width, s.skimmer_channels = self.beam.value(), self.skim.value()
        s.offline_lock = self.offline.isChecked()
        s.check_updates_startup = self.auto_update.isChecked()
        s.compute_mode = self.cmode.currentData()
        s.cuda_device, s.cpu_threads, s.oom_fallback = self.cuda.value(), self.threads.value(), self.oom.isChecked()
        s.callsign = self.call.text().strip().upper()
        s.name = self.name.text().strip().upper()
        s.grid, s.qth = self.grid.text().strip().upper(), self.qth.text().strip()
        s.exchange, s.rig_desc = self.exch.text().strip(), self.rigdesc.text().strip()
        s.language = self.lang.currentData() or "en"
        s.show_prosigns, s.wabun = self.prosign.isChecked(), self.wabun.isChecked()
        s.theme = self.theme.currentData()
        s.rx_font, s.tx_font = self.rxfont.currentFont().family(), self.txfont.currentFont().family()
        s.font_size = self.fsize.value()
        s.tentative_color, s.confirmed_color = self.tent.text(), self.confc.text()
        s.colormap = self.cmap.currentData()
        s.adif_dir, s.transcript_dir, s.wav_dir = self.adif_dir.text(), self.tr_dir.text(), self.wav_dir.text()
        s.timestamp_format = self.tsfmt.currentData()
        s.timestamp_zone = self._zone()
        s.timestamp_tx = self.ts_tx.isChecked()
        s.autosave_transcript = self.autosave.isChecked()
        macros = self._macro_list()
        s.macros = macros
        return s
