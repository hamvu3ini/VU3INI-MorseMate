"""(i) information icons: hover to see what a control does; the popup closes the moment the mouse leaves.

``InfoIcon(key)`` looks its text up in ``INFO``. ``decorate_form(form)`` adds an icon to every row of a
QFormLayout whose label (or checkbox text) has an entry, so Settings pages get icons automatically.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QBoxLayout, QFormLayout, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget)

# --------------------------------------------------------------------------- help texts
# key -> (title, body). Body may use simple HTML (<b>, <br>, <ul><li>).
INFO: dict[str, tuple[str, str]] = {
    # ---- header / main window
    "theme": ("Theme", "Switches between the <b>Dark</b> ham-shack theme and the <b>Light</b> daylight theme. "
              "Your choice is remembered. Shortcut: Ctrl+D."),
    "settings": ("Settings", "Opens every option: radio, audio, decoder, compute, station, appearance, time zone, "
                 "macros and updates. Shortcut: Ctrl+comma."),
    "updates": ("Check for updates", "Looks on GitHub (hamvu3ini/VU3INI-MorseMate) for a newer MorseMate. If there is "
                "one you can read what changed and install it with one click. Your settings, logs and macros are kept."),
    "rig": ("Transceiver", "Choose your radio. This sets the correct command language (Icom CI-V or Yaesu CAT), "
            "default CI-V address, baud rate and stop bits.<ul><li>IC-7300 / IC-7300MK2: Icom CI-V</li>"
            "<li>FTDX10 / FT-710: Yaesu CAT</li></ul>"),
    "com": ("COM port", "The radio's USB serial port used for control (CAT / CI-V). Ports MorseMate recognises are "
            "marked <b>[CAT]</b>. On Yaesu radios use the <b>Enhanced</b> COM port; the <b>Standard</b> port is for "
            "DTR/RTS keying."),
    "refresh": ("Rescan", "Searches again for COM ports and sound devices, e.g. after you plug in or switch on "
                "the radio."),
    "audio_in": ("Audio input", "Where the received audio comes from - normally the radio's <b>USB Audio CODEC</b> "
                 "(Icom) or <b>USB Audio Device</b> (Yaesu)."),
    "connect": ("Connect / Disconnect", "Opens the COM port and starts reading the radio (frequency, mode, keyer "
                "speed...). The badge at the top turns green when connected."),
    "vfo": ("VFO A / VFO B", "Selects which VFO the frequency display and the kHz box work on."),
    "freq": ("Frequency entry", "Type a frequency in <b>kHz</b> (for example 14025 or 7012.5) and press Enter to tune "
             "the selected VFO."),
    "mode": ("Mode", "<b>CW</b> - normal CW (Yaesu CW-U).<br><b>CW-R</b> - CW reverse: the radio listens on the "
             "opposite sideband (Yaesu CW-L). Use CW-R to move an interfering signal to the other side of your "
             "signal."),
    "filter": ("Filter (FIL1 / FIL2 / FIL3)", "Chooses the radio's IF filter width - narrower filters remove nearby "
               "signals and noise, wider ones make tuning easier.<ul>"
               "<li><b>FIL1</b> - widest (IC-7300 default 1.2 kHz; FTDX10/FT-710: 1200 Hz in MorseMate)</li>"
               "<li><b>FIL2</b> - medium (IC-7300 default 500 Hz; Yaesu: 500 Hz)</li>"
               "<li><b>FIL3</b> - narrowest (IC-7300 default 250 Hz; Yaesu: 250 Hz)</li></ul>"
               "Icom widths are whatever you have set in the radio's FIL menu. The Yaesu widths can be changed in "
               "Settings > Radio."),
    "wpm": ("Keyer speed (WPM)", "Sending speed of the radio's internal keyer in words per minute (5-50). "
            "Text you type and macros are sent at this speed."),
    "bkin": ("Break-in (BK-IN)", "The radio only <b>transmits</b> CW when break-in is on - otherwise you only hear "
             "the sidetone.<ul><li><b>Off</b> - practice: sidetone only, no RF</li>"
             "<li><b>Semi</b> - transmits while sending, returns to receive after the BK-IN delay</li>"
             "<li><b>Full</b> - QSK: hear between dots and dashes</li></ul>"
             "Yaesu radios switch break-in on/off here; Semi or Full is chosen in the radio menu (CW BK-IN TYPE)."),
    "pitch": ("Pitch / sidetone", "The CW tone you hear (400-900 Hz) and the offset the radio uses. Setting it to the "
              "same value as the waterfall marker makes received signals land under the marker."),
    "tune": ("TUNE", "Starts the radio's internal antenna tuner, like pressing TUNE on the radio. "
             "<b>Transmits.</b> Put any linear amplifier in standby first. ESC stops it."),
    "swr": ("TEST SWR", "Transmits a short low-power carrier (default 10 W for 3 s) and reads the radio's SWR meter. "
            "Stops at once if SWR is above the safety limit and restores your mode and power afterwards. "
            "<b>Transmits.</b> Green &lt;1.5, amber &lt;2.5, red above."),
    "abort": ("TX ABORT (ESC)", "Stops all transmission immediately: clears queued text, stops the keyer, and ends "
              "TUNE or TEST SWR. The ESC key does the same from anywhere in the window."),
    "start_rx": ("Start / Stop RX", "Starts or stops listening to the audio input and decoding CW. Shortcut: F9."),
    "autotune": ("Autotune", "Moves the red marker exactly onto the strongest signal near it, so the decoder is "
                 "centred. Shortcut: Ctrl+T."),
    "bw": ("Decode bandwidth", "How wide a slice of audio around the marker is decoded (blue band on the waterfall). "
           "<b>100-250 Hz</b> rejects nearby stations; <b>400-800 Hz</b> copes with drifting signals."),
    "marker": ("Marker frequency", "The audio frequency being decoded. Click the waterfall, drag, or use the mouse "
               "wheel (10 Hz steps) to move it."),
    "model": ("Decoder", "<ul><li><b>Standard</b> - DeepCW neural model, 400-1200 Hz view, best for weak and "
              "fading signals</li><li><b>Narrow/Fast</b> - smaller neural model, very fast, needs accurate tuning "
              "(use Autotune)</li><li><b>ggmorse DSP</b> - classic tone decoder, no AI, good on strong clean "
              "signals</li></ul>"),
    "nr": ("NR - noise reduction", "Neural noise reduction (HamNoise CW model). Mainly for listening; it is only fed "
           "to the decoder if you choose that in Settings > Audio, because DeepCW already copes well with noise."),
    "level": ("Input level", "Audio level from the radio. Keep it in the green-amber area; red means clipping - "
              "lower the radio's USB audio output level or the Windows recording level."),
    "snr": ("SNR", "Signal-to-noise ratio of the decoded signal in dB. Above about 10 dB copies easily; "
            "below 3 dB is very weak."),
    "conf": ("Confidence", "How sure the neural decoder is about the latest characters (average probability)."),
    "open_wav": ("Open WAV", "Decodes a recorded .wav file instead of live audio - handy for testing without a radio."),
    "rec": ("Record", "Records the received audio to a .wav file in the recordings folder (Settings > Storage)."),
    "rx_find": ("Search", "Highlights every place the text appears in the RX window. Press Enter to jump to the next "
                "one. Shortcut: Ctrl+F."),
    "rx_filter": ("Filter lines", "Shows only the RX lines that contain the search text."),
    "rx_export": ("Export", "<b>.txt</b> saves the decoded text as it is; <b>.log</b> adds a header with your call, "
                  "rig, frequency and time. Shortcut: Ctrl+S."),
    "rx_pane": ("RX window", "Decoded text. <b>Dim italic</b> characters are tentative and may still change; "
                "<b>solid</b> characters are confirmed. Double-click a callsign or RST to copy it into the logger; "
                "right-click for more options. Timestamps use the zone chosen in Settings > Storage."),
    "live": ("Live type-ahead", "When ticked, each word is sent as soon as you type a space, instead of waiting for "
             "Enter."),
    "edit_macros": ("Edit macros", "Change the label and text of the F1-F12 buttons. You can also right-click any "
                    "macro button and choose <b>Edit</b>."),
    "tx_input": ("TX text", "Type what you want to send and press Enter. Prosigns can be typed as &lt;AR&gt; "
                 "&lt;SK&gt; &lt;BT&gt; &lt;KN&gt;. ESC stops sending."),
    "tx_log": ("Sent text", "Everything you transmit, with a timestamp. Characters turn bold as the radio sends them; "
               "[aborted] marks text stopped with ESC."),
    "macros": ("Macro buttons F1-F12", "Click (or press Ctrl+F1...Ctrl+F12) to send a stored message. Tags such as "
               "{MYCALL} and {HISCALL} are filled in automatically. Right-click a button to edit it."),
    "log_call": ("Call", "The other station's callsign. Used for {HISCALL} in macros and saved to the ADIF log."),
    "log_rst": ("RST sent / received", "Signal reports. Left: the report you send ({RST} in macros). Right: the report "
                "you receive. 5NN is read as 599."),
    "log_name": ("Name", "The other operator's name ({NAME} in macros)."),
    "log_qth": ("QTH", "The other operator's location ({QTH} in macros)."),
    "log_note": ("Note", "Any comment to store with the QSO in the ADIF log."),
    "log_btn": ("Log QSO", "Saves the contact to today's ADIF file (Settings > Storage) with the radio's frequency "
                "and the UTC time. Shortcut: Ctrl+L."),
    "compute": ("Compute device", "Where the neural decoder runs: CPU, NVIDIA CUDA (GPU) or Hybrid. If the GPU runs "
                "out of memory MorseMate switches to CPU automatically."),
    "rx_wpm": ("RX WPM", "Estimated speed of the station you are receiving."),
    "cat": ("CAT status", "Radio connection: model, COM port and baud rate, or the last error."),
    "clock": ("Clocks", "UTC time, and the time in your chosen timestamp zone (Settings > Storage, Logging & Time)."),

    # ---- Settings: Radio
    "Transceiver profile:": ("Transceiver profile", "Selects the radio model; sets command set, CI-V address, baud "
                             "rate and stop bits."),
    "Control backend:": ("Control backend", "<b>Native</b> - MorseMate talks to the radio itself (recommended).<br>"
                         "<b>Hamlib rigctld</b> - uses the bundled Hamlib 4.7.2 server instead, useful if other "
                         "programs need to share the radio."),
    "CI-V address (Icom):": ("CI-V address", "The Icom radio's CI-V address in hex. Default 0x94 for IC-7300 and "
                             "0xB6 for IC-7300MK2. Must match MENU > SET > Connectors > CI-V > CI-V Address."),
    "Baud rate:": ("Baud rate", "Serial speed. Must match the radio: IC-7300 CI-V USB Baud Rate (115200), FTDX10 / "
                   "FT-710 CAT RATE (38400)."),
    "Keying method:": ("Keying method", "<b>Native CAT/CI-V Text</b> - the radio's own keyer sends the text "
                       "(smoothest timing, recommended).<br><b>DTR / RTS</b> - MorseMate keys a serial control line on "
                       "the secondary COM port; set the radio's USB keying / PC KEYING menu to match."),
    "Primary COM port (CAT/CI-V):": ("Primary COM port", "The control port: Icom CI-V port, or the Yaesu "
                                     "<b>Enhanced</b> COM port."),
    "Secondary COM port (DTR/RTS):": ("Secondary COM port", "Only for DTR/RTS keying: the Yaesu <b>Standard</b> COM "
                                      "port or the IC-7300MK2's second port."),
    "PTT/keying lead delay:": ("Lead delay", "Wait after keying PTT before the first element (DTR/RTS keying), so "
                               "relays or an amplifier have switched."),
    "PTT/keying tail delay:": ("Tail delay", "Keep PTT on this long after the last element (DTR/RTS keying)."),
    "Radio poll interval:": ("Poll interval", "How often MorseMate reads frequency, mode and speed from the radio."),
    "TEST SWR power:": ("TEST SWR power", "RF power used for the SWR test carrier. Your normal power is restored "
                        "afterwards."),
    "TEST SWR duration:": ("TEST SWR duration", "How long the test carrier is transmitted."),
    "TEST SWR safety limit:": ("SWR safety limit", "The test stops at once if the SWR rises above this value."),
    "Ask for confirmation before TUNE / TEST SWR transmit": (
        "Confirm before transmitting", "Shows a warning before TUNE or TEST SWR puts a carrier on the air."),
    "Yaesu FIL1 width:": ("Yaesu FIL1 width", "IF width the FIL1 choice sets on FTDX10 / FT-710 (SH command)."),
    "Yaesu FIL2 width:": ("Yaesu FIL2 width", "IF width the FIL2 choice sets on FTDX10 / FT-710."),
    "Yaesu FIL3 width:": ("Yaesu FIL3 width", "IF width the FIL3 choice sets on FTDX10 / FT-710."),
    # ---- Settings: Audio
    "Audio API:": ("Audio API", "Windows sound system. <b>WASAPI</b> gives the lowest delay; use DirectSound or MME "
                   "if a device does not appear."),
    "Input device (radio RX audio):": ("Input device", "The radio's USB audio input (receive audio)."),
    "Output device (monitor):": ("Output device", "Where noise-reduced audio is played if monitoring is on "
                                 "(PC speakers or headphones)."),
    "Sample rate:": ("Sample rate", "Capture rate for the audio device. 48000 Hz works with all supported radios."),
    "Decoder model:": ("Decoder model", "Default decoder: Standard DeepCW (best for weak signals), Narrow/Fast "
                       "DeepCW, or the ggmorse-style DSP decoder."),
    "Pitch centre:": ("Pitch centre", "Default position of the waterfall marker (should match the radio's CW "
                      "pitch)."),
    "Decode bandwidth:": ("Decode bandwidth", "Default width of the decoded audio slice (100-800 Hz)."),
    "Enable neural noise reduction (HamNoise CW)": ("Noise reduction", "Runs the HamNoise CW denoiser on the "
                                                    "received audio."),
    "Noise reduction level:": ("Noise reduction level", "0 % = off, 100 % = fully denoised audio."),
    "Feed noise-reduced audio to the decoder": ("NR to decoder", "Decode the cleaned audio instead of the original. "
                                                "Try it on noisy bands; leave off if decoding gets worse."),
    "Play noise-reduced audio on the output device": ("NR monitor", "Listen to the cleaned audio on the output "
                                                      "device."),
    "Confidence threshold:": ("Confidence threshold", "Confirmed characters below this probability are shown as _ "
                              "instead of a guess. 0 = show everything."),
    "CTC beam width:": ("CTC beam width", "0 = fast greedy decoding. Higher values search more alternatives for "
                        "the tentative text (slower, sometimes more accurate)."),
    "Skimmer channels:": ("Skimmer channels", "Also decode up to 6 other signals on the waterfall at the same time "
                          "(shown in the list beside the RX window)."),
    "Offline mode lock (never use the network)": ("Offline lock", "When on, MorseMate never connects to the "
                                                  "internet - no update or model checks."),
    "Online updates:": ("Model updates", "Checks the e04/deepcw-engine project for newer decoder models. Tick "
                        "<b>Download</b> to fetch them (your original models are kept)."),
    "Download newer models": ("Download models", "Download newer DeepCW models when found."),
    "Software update:": ("Software update", "Checks your GitHub releases for a newer MorseMate and installs it."),
    "Check for MorseMate updates at startup": ("Automatic update check", "Once a day at start-up, look for a newer "
                                               "version and show a banner if one is found. Nothing is installed "
                                               "without your OK."),
    # ---- Settings: Compute
    "Compute mode:": ("Compute mode", "<ul><li><b>Auto</b> - GPU if available</li><li><b>CPU Only</b></li>"
                      "<li><b>NVIDIA GPU Only</b></li><li><b>Hybrid</b> - main decoder on GPU, skimmer channels on "
                      "CPU</li></ul>CW decoding is light, so CPU is fine on most PCs."),
    "CUDA device index:": ("CUDA device", "Which NVIDIA GPU to use when you have more than one (0 = first)."),
    "CPU worker threads:": ("CPU threads", "Threads used by the neural decoder on the CPU. Automatic is best."),
    "Automatic CUDA out-of-memory fallback to CPU": ("OOM fallback", "If the GPU runs out of memory, switch to the "
                                                     "CPU without stopping the decoder."),
    "Detected:": ("Detected hardware", "What MorseMate found on this PC: CPU threads, memory, NVIDIA GPU."),
    # ---- Settings: Station
    "Operator callsign:": ("Callsign", "Your callsign - used for {MYCALL} in macros and in the ADIF log."),
    "Name:": ("Name", "Your name - {MYNAME} in macros."),
    "Grid square:": ("Grid square", "Your Maidenhead locator (e.g. NL76) - {MYGRID}, and MY_GRIDSQUARE in the log."),
    "QTH:": ("QTH", "Your location - {MYQTH} in macros."),
    "Contest exchange:": ("Contest exchange", "Serial number or exchange - {EXCH} in macros."),
    "Rig description:": ("Rig description", "Text for {RIG} in macros (e.g. FTDX10 100W)."),
    "UI language:": ("Language", "Language of the main buttons. Add more by placing a translated JSON file in the "
                     "locales folder."),
    "Show prosigns as <AR> <SK> <BT> <KN>": ("Prosigns", "Show prosigns in angle brackets in decoded text."),
    "Wabun (Japanese kana) display in DSP decoder": ("Wabun", "Decode Japanese Wabun code (DSP decoder only)."),
    # ---- Settings: Appearance
    "Theme:": ("Theme", "Dark or Light colours."),
    "RX terminal font:": ("RX font", "Font of the decoded text. A monospaced font (Consolas) keeps columns aligned."),
    "TX terminal font:": ("TX font", "Font of the TX box and sent text."),
    "Font size:": ("Font size", "Size of the RX/TX text (10-28 pt)."),
    "Tentative text colour:": ("Tentative colour", "Colour of characters that may still change."),
    "Confirmed text colour:": ("Confirmed colour", "Colour of final decoded characters."),
    "Waterfall colour map:": ("Colour map", "Colours of the waterfall. Classic Amber is easy on the eyes at night."),
    # ---- Settings: Storage & time
    "ADIF logs folder:": ("ADIF folder", "Where logged QSOs are saved (one .adi file per day)."),
    "RX transcripts folder:": ("Transcripts folder", "Where decoded text is auto-saved and exported."),
    "WAV recordings folder:": ("Recordings folder", "Where audio recordings are saved."),
    "Timestamp time zone:": ("Time zone", "Time zone for the timestamps in the RX and TX windows and the second "
                             "clock in the status bar. Type a city to search, e.g. <b>Kolkata</b> for India "
                             "(UTC+05:30). Choose <b>UTC</b> for normal ham-radio practice. Daylight saving is "
                             "handled automatically. ADIF log times always stay in UTC."),
    "Timestamp format:": ("Timestamp format", "24-hour, 12-hour (AM/PM), full ISO-8601 date and time, or date + "
                          "time."),
    "Preview:": ("Preview", "How a timestamp will look with the current choices."),
    "Timestamp transmitted text in the TX window too": ("TX timestamps", "Put a timestamp in front of every message "
                                                        "you send in the TX window."),
    "Auto-save session transcript": ("Auto-save", "Continuously save decoded text to a daily file in the transcripts "
                                     "folder."),
}


# --------------------------------------------------------------------------- popup
class _InfoPopup(QFrame):
    _instance: "_InfoPopup | None" = None

    def __init__(self) -> None:
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setObjectName("InfoPopup")
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.label.setMaximumWidth(380)
        lay.addWidget(self.label)

    @classmethod
    def get(cls) -> "_InfoPopup":
        if cls._instance is None:
            cls._instance = _InfoPopup()
        return cls._instance

    def show_for(self, anchor: QWidget, title: str, body: str) -> None:
        app = QGuiApplication.instance()
        dark = "#f4f6f8" not in (app.styleSheet() if app else "")      # light theme background colour
        bg, fg, border, accent = ("#1b222b", "#e6edf3", "#4dd0e1", "#ffb347") if dark else \
            ("#ffffff", "#0d1720", "#00708a", "#b35900")
        self.setStyleSheet(f"QFrame#InfoPopup {{ background:{bg}; border:1px solid {border}; border-radius:6px; }}"
                           f"QLabel {{ background:transparent; color:{fg}; font-size:9.5pt; }}")
        self.label.setText(f"<b style='color:{accent}'>{title}</b><br>{body}")
        self.label.setMinimumWidth(min(380, max(200, 6 * len(title))))
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(anchor.width() + 4, anchor.height() + 2))
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            if pos.x() + self.width() > geo.right():
                pos.setX(max(geo.left(), anchor.mapToGlobal(QPoint(0, 0)).x() - self.width() - 4))
            if pos.y() + self.height() > geo.bottom():
                pos.setY(max(geo.top(), anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 2))
        self.move(pos)
        self.show()
        self.raise_()


class InfoIcon(QWidget):
    """Small circled 'i'. Hover shows the help popup; leaving hides it immediately."""

    def __init__(self, key: str, parent: QWidget | None = None, title: str | None = None,
                 body: str | None = None) -> None:
        super().__init__(parent)
        self.key = key
        entry = INFO.get(key)
        self.title = title or (entry[0] if entry else key.rstrip(":"))
        self.body = body or (entry[1] if entry else "")
        self.setObjectName("InfoIcon")
        self.setFixedSize(QSize(16, 16))
        self.setCursor(Qt.WhatsThisCursor)
        self.setAccessibleName(f"Information: {self.title}")
        self.setAccessibleDescription(self.body)
        self._hover = False

    @property
    def popup(self) -> _InfoPopup:
        return _InfoPopup.get()

    def popup_visible(self) -> bool:
        return self.popup.isVisible() and self._hover

    def enterEvent(self, e) -> None:  # noqa: N802
        self._hover = True
        self.update()
        self.popup.show_for(self, self.title, self.body)

    def leaveEvent(self, e) -> None:  # noqa: N802
        self._hover = False
        self.update()
        self.popup.hide()

    def hideEvent(self, e) -> None:  # noqa: N802
        if self._hover:
            self._hover = False
            self.popup.hide()

    def mousePressEvent(self, e) -> None:  # noqa: N802
        e.accept()   # don't pass clicks to the control underneath

    def paintEvent(self, e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        app = QGuiApplication.instance()
        ss = app.styleSheet() if app else ""
        light = "#f4f6f8" in ss
        color = QColor("#00708a" if light else "#4dd0e1")
        if self._hover:
            color = QColor("#b35900" if light else "#ffb347")
        r = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
        p.setPen(QPen(color, 1.4))
        p.setBrush(QColor(color.red(), color.green(), color.blue(), 40 if not self._hover else 70))
        p.drawEllipse(r)
        f = QFont("Georgia")
        f.setBold(True)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(color)
        p.drawText(r, Qt.AlignCenter, "i")
        p.end()


def with_info(widget: QWidget, key: str, spacing: int = 3) -> QWidget:
    """Wrap ``widget`` and an InfoIcon in a container (for grid / form cells)."""
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    h.addWidget(widget, 1)
    h.addWidget(InfoIcon(key), 0, Qt.AlignVCenter)
    return box


def add_info(layout, widget: QWidget, key: str) -> InfoIcon:
    """Insert an InfoIcon right after ``widget`` in a box layout."""
    icon = InfoIcon(key)
    idx = layout.indexOf(widget)
    if idx < 0:
        layout.addWidget(icon)
    else:
        layout.insertWidget(idx + 1, icon, 0, Qt.AlignVCenter)
    return icon


def decorate_form(form: QFormLayout) -> int:
    """Add an InfoIcon to every row whose label / checkbox text has a help entry. Returns icons added."""
    added = 0
    for row in range(form.rowCount()):
        label_item = form.itemAt(row, QFormLayout.LabelRole)
        field_item = form.itemAt(row, QFormLayout.FieldRole) or form.itemAt(row, QFormLayout.SpanningRole)
        if field_item is None:
            continue
        if field_item.widget() is None and isinstance(field_item.layout(), QBoxLayout):
            box = field_item.layout()
            text = label_item.widget().text().replace("&&", "&") if label_item and label_item.widget() else ""
            has_icon = any(isinstance(box.itemAt(i).widget(), InfoIcon) for i in range(box.count()))
            if text in INFO and not has_icon:
                stretch_at = box.count() - 1 if box.count() and box.itemAt(box.count() - 1).spacerItem() else box.count()
                box.insertWidget(stretch_at, InfoIcon(text))
                added += 1
            continue
        if field_item.widget() is None:
            continue
        field = field_item.widget()
        if field.findChild(InfoIcon) is not None or isinstance(field, InfoIcon):
            continue
        key = None
        if label_item is not None and isinstance(label_item.widget(), QLabel):
            key = label_item.widget().text().replace("&&", "&")
        if (not key or key not in INFO) and isinstance(field, QAbstractButton):
            key = field.text()
        if not key or key not in INFO:
            continue
        role = QFormLayout.FieldRole if form.itemAt(row, QFormLayout.FieldRole) else QFormLayout.SpanningRole
        form.removeItem(field_item)
        container = with_info(field, key)
        form.setWidget(row, role, container)
        added += 1
    return added
