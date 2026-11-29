"""UI tests: splash gate, theme switching, help search, settings persistence, branding."""
import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel

from morsemate import adif, config, macros
from morsemate.compute import CPU, ComputeManager, HardwareInfo
from morsemate.ui import theme
from morsemate.ui.help_window import HelpWindow, index_sections, load_help_markdown, search_sections
from morsemate.ui.legal import ACCEPT_SENTENCE
from morsemate.ui.splash import SPLASH_H, SPLASH_W, TermsSplash
from morsemate.version import FOOTER_TEXT


@pytest.fixture
def cpu_compute():
    return ComputeManager("CPU Only", hardware=HardwareInfo(providers=[CPU], cpu_count=4))


@pytest.fixture
def window(qtbot, cpu_compute):
    from morsemate.ui.main_window import MainWindow
    w = MainWindow(config.Settings(), cpu_compute)
    qtbot.addWidget(w)
    w.resize(1300, 860)
    w.show()
    qtbot.waitExposed(w)
    return w


# ------------------------------------------------------------------ splash gate
def test_splash_is_4x3_inches_frameless_modal(qtbot):
    s = TermsSplash()
    qtbot.addWidget(s)
    assert (s.width(), s.height()) == (SPLASH_W, SPLASH_H) == (384, 288)
    assert s.windowFlags() & Qt.FramelessWindowHint
    assert s.isModal()
    html = s.text.toPlainText()
    for needle in ("e04", "deepcw-engine", "Hamlib", "N0NB", "George Baltz", "ONNX Runtime", "PySide6",
                   "NumPy", "PortAudio", "PySerial", "Inno Setup", "Personal & Amateur Radio Use Only",
                   "Operator Responsibility", "No Warranty", "WPC", "FCC", "Ofcom"):
        assert needle in html, needle
    assert ACCEPT_SENTENCE in html
    assert "Created by Sasanka Boruah (VU3INI)" in [w.text() for w in s.findChildren(QLabel)]
    logo = s.logo.pixmap().toImage()
    assert logo.pixelColor(1, 1).alpha() == 0          # corner transparent -> circular crop
    assert logo.pixelColor(logo.width() // 2, logo.height() // 2).alpha() == 255


def test_gate_blocks_until_agree(qtbot):
    from morsemate import app as appmod
    qapp = QApplication.instance()
    created = []

    def click_agree():
        for w in qapp.topLevelWidgets():
            if isinstance(w, TermsSplash) and w.isVisible():
                created.append("splash")
                assert not any(type(x).__name__ == "MainWindow" for x in qapp.topLevelWidgets() if x.isVisible())
                qtbot.mouseClick(w.agree_btn, Qt.LeftButton)
    QTimer.singleShot(200, click_agree)
    assert appmod.run_gate(qapp) is True
    assert created == ["splash"]


@pytest.mark.parametrize("how", ["exit", "escape", "close"])
def test_gate_decline_paths_never_accept(qtbot, how):
    from morsemate import app as appmod
    qapp = QApplication.instance()

    def act():
        for w in qapp.topLevelWidgets():
            if isinstance(w, TermsSplash) and w.isVisible():
                if how == "exit":
                    qtbot.mouseClick(w.exit_btn, Qt.LeftButton)
                elif how == "escape":
                    qtbot.keyClick(w, Qt.Key_Escape)
                else:
                    w.close()
    QTimer.singleShot(200, act)
    assert appmod.run_gate(qapp) is False


def test_splash_accept_without_click_is_rejected(qtbot):
    s = TermsSplash()
    qtbot.addWidget(s)
    s.done(QDialog.Accepted)            # programmatic accept / Enter on another control
    assert s.result() == QDialog.Rejected


# ------------------------------------------------------------------ main window branding
def test_footer_bottom_left_and_logo_top_left(window):
    assert window.footer.text() == FOOTER_TEXT == "By Sasanka Boruah -VU3INI"
    fpos = window.footer.mapTo(window, QPoint(0, 0))
    assert fpos.x() < 40 and fpos.y() > window.height() - 60
    lpos = window.logo.mapTo(window, QPoint(0, 0))
    assert lpos.x() < 60 and lpos.y() < 60
    img = window.logo.pixmap().toImage()
    assert img.pixelColor(0, 0).alpha() == 0 and img.pixelColor(img.width() // 2, img.height() // 2).alpha() == 255
    assert window.title.text() == "VU3INI MorseMate"
    assert "Compute:" in window.dev_lbl.text() and "UTC" in window.utc_lbl.text()


def test_theme_switching_and_persistence(window):
    qapp = QApplication.instance()
    assert window.s.theme == "Dark"
    assert theme.palette("Dark")["bg"] in qapp.styleSheet()
    window.toggle_theme()
    assert window.s.theme == "Light"
    assert theme.palette("Light")["bg"] in qapp.styleSheet()
    assert config.load_settings().theme == "Light"
    window.toggle_theme()
    assert config.load_settings().theme == "Dark"


def test_rx_pane_tentative_vs_confirmed(window):
    from morsemate.deepcw import DecodeUpdate
    window._on_text(DecodeUpdate("CQ DE VU3INI", " K", 0.9, 10))
    assert window.rx.toPlainText().endswith("CQ DE VU3INI K")
    assert window.rx.confirmed_text().endswith("CQ DE VU3INI")
    window._on_text(DecodeUpdate(" K", " 5N", 0.9, 10))
    assert window.rx.toPlainText().endswith("CQ DE VU3INI K 5N")
    assert window.rx.confirmed_text().endswith("VU3INI K")


def test_click_capture_and_adif_logging(window, tmp_path):
    window.s.adif_dir = str(tmp_path)
    window._capture("W1AW/P")
    window._capture("5NN")
    assert window.log_call.text() == "W1AW/P" and window.log_rst_r.text() == "599"
    window.log_name.setText("HIRAM")
    window.log_qso()
    recs = adif.AdifLog(window.adif_log_path()).records()
    assert recs[-1]["CALL"] == "W1AW/P" and recs[-1]["MODE"] == "CW" and recs[-1]["NAME"] == "HIRAM"
    assert window.log_call.text() == ""


def test_export_txt_and_log(window, tmp_path):
    from morsemate.deepcw import DecodeUpdate
    window._on_text(DecodeUpdate("TEST DE VU3INI", "", 1.0, 10))
    window.write_export(tmp_path / "a.txt", ".txt")
    window.write_export(tmp_path / "a.log", ".log")
    assert "TEST DE VU3INI" in (tmp_path / "a.txt").read_text()
    assert (tmp_path / "a.log").read_text().startswith("# VU3INI MorseMate")


def test_macro_expansion():
    out = macros.expand("{HISCALL} DE {MYCALL} UR {RST} {unknown}", {"{HISCALL}": "W1AW", "{MYCALL}": "VU3INI",
                                                                    "{RST}": "599"})
    assert out == "W1AW DE VU3INI UR 599 {unknown}"


def test_transmit_without_radio_warns(window):
    assert window.transmit("CQ") is None
    assert "Not connected" in window.banner.text()


# ------------------------------------------------------------------ help
def test_help_indexing_and_search(qtbot):
    secs = index_sections(load_help_markdown())
    titles = [s.title for s in secs]
    for t in ("Quick start (Windows 10/11)", "Icom IC-7300", "Icom IC-7300MK2", "Yaesu FTDX10", "Yaesu FT-710",
              "How DeepCW neural decoding works", "Macro tags", "Keyboard shortcuts", "ADIF logging",
              "Troubleshooting COM and audio"):
        assert t in titles, t
    hits = search_sections(secs, "CAT RATE")
    assert {"Yaesu FTDX10", "Yaesu FT-710"} <= {h.title for h in hits}
    assert [h.title for h in search_sections(secs, "zzqqxx")] == []
    hw = HelpWindow()
    qtbot.addWidget(hw)
    qtbot.keyClicks(hw.search, "B6h")
    assert hw.toc.count() >= 1 and "IC-7300MK2" in hw.toc.item(0).text()
    assert hw.highlight_count >= 1


# ------------------------------------------------------------------ settings
def test_settings_persistence_roundtrip(tmp_path):
    p = tmp_path / "s.json"
    s = config.Settings(rig="IC-7300MK2", civ_address=0xB6, compute_mode="Hybrid CPU+GPU", font_size=18,
                        colormap="Magma", timestamp_format="hh:mm:ss AM/PM (12 h)", keying="DTR",
                        timestamp_zone="Asia/Kolkata")
    s.macros[0] = ["CQ", "CQ TEST {MYCALL}"]
    config.save_settings(s, p)
    r = config.load_settings(p)
    assert (r.rig, r.civ_address, r.compute_mode, r.font_size, r.colormap, r.timestamp_format, r.keying) == \
           ("IC-7300MK2", 0xB6, "Hybrid CPU+GPU", 18, "Magma", "hh:mm:ss AM/PM (12 h)", "DTR")
    assert r.timestamp_zone == "Asia/Kolkata"
    assert r.macros[0] == ["CQ", "CQ TEST {MYCALL}"]
    p.write_text('{"font_size": "huge", "theme": "Light", "unknown_key": 1}')
    r2 = config.load_settings(p)
    assert r2.font_size == 14 and r2.theme == "Light"


def test_settings_dialog_returns_edits(qtbot):
    from morsemate.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(config.Settings())
    qtbot.addWidget(d)
    d.rig.setCurrentIndex(d.rig.findData("IC-7300MK2"))
    assert d.civ.text() == "0xB6"
    d.cmode.setCurrentIndex(d.cmode.findData("CPU Only"))
    d.fsize.setValue(22)
    d.call.setText("vu3ini")
    d.macro_table.item(0, 1).setText("TEST {MYCALL}")
    r = d.result_settings()
    assert (r.rig, r.civ_address, r.compute_mode, r.font_size, r.callsign) == \
           ("IC-7300MK2", 0xB6, "CPU Only", 22, "VU3INI")
    assert r.macros[0][1] == "TEST {MYCALL}"
    assert d.tabs.count() == 7


def test_about_dialog_contents(qtbot):
    from morsemate.ui.about import AboutDialog
    a = AboutDialog()
    qtbot.addWidget(a)
    info = a.findChild(QLabel, "AboutInfo").text()
    assert "hamvu3ini@gmail.com" in info and "mailto:" in info and "Sasanka Boruah" in info


# ------------------------------------------------------------------ TUNE / TEST SWR buttons
def test_tune_and_swr_buttons(window, qtbot, mock_serial):
    from morsemate.rig.factory import create_rig
    from test_tune_swr import IcomRadio
    assert window.tune_btn.text() == "TUNE" and window.swr_btn.text() == "TEST SWR"
    window.start_swr_test()                       # not connected -> warning, no transmit
    assert "Connect to the radio" in window.banner.text()
    radio = IcomRadio(swr_raw=24)
    window.rig = create_rig("IC-7300", "Native (pyserial)", "COM9", 115200, 0x94, transport=mock_serial(radio))
    window.s.confirm_tx_tests = False
    window.s.swr_test_seconds = 1.0
    window.start_swr_test()
    assert not window.swr_btn.isEnabled()
    qtbot.waitUntil(lambda: window.swr_btn.isEnabled(), timeout=5000)
    assert "SWR 1.2" in window.banner.text() and window.swr_lbl.text().startswith("SWR 1.2")
    assert radio.ptt is False and radio.power == 255
    radio.tune_polls = 1
    window.start_tune()
    qtbot.waitUntil(lambda: window.tune_btn.isEnabled(), timeout=8000)
    assert "tuned" in window.banner.text().lower()
    # ESC during a long SWR test unkeys
    window.s.swr_test_seconds = 8.0
    window.start_swr_test()
    qtbot.wait(300)
    window.abort_tx()
    qtbot.waitUntil(lambda: window.swr_btn.isEnabled(), timeout=3000)
    assert radio.ptt is False and "aborted" in window.banner.text()
    window.rig.close()
    window.rig = None
