"""v1.1 features: time-zone timestamps, macro editing, (i) info icons, GitHub updater."""
import datetime as dt
import hashlib
import io
import json
import threading
import urllib.error
import zipfile

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QApplication, QFormLayout

from morsemate import config, timefmt, updater
from morsemate.compute import CPU, ComputeManager, HardwareInfo

WHEN = dt.datetime(2026, 11, 29, 6, 30, 5, tzinfo=dt.timezone.utc)


@pytest.fixture
def window(qtbot):
    from morsemate.ui.main_window import MainWindow
    w = MainWindow(config.Settings(), ComputeManager("CPU Only", hardware=HardwareInfo(providers=[CPU])))
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    qtbot.waitExposed(w)
    return w


# ================================================================== 1. time zones
@pytest.mark.parametrize("zone,fmt,expected", [
    ("UTC", "HH:MM:SS (24 h)", "06:30:05Z"),
    ("Asia/Kolkata", "HH:MM:SS (24 h)", "12:00:05 IST"),
    ("Asia/Kolkata", "hh:mm:ss AM/PM (12 h)", "12:00:05 PM IST"),
    ("Asia/Kolkata", "ISO-8601 date + time", "2026-11-29T12:00:05+05:30"),
    ("UTC+05:30", "HH:MM:SS (24 h)", "12:00:05 UTC+05:30"),
    ("America/New_York", "YYYY-MM-DD HH:MM:SS", "2026-11-29 01:30:05 EST"),
    ("Asia/Kathmandu", "HH:MM:SS (24 h)", "12:15:05 UTC+05:45"),
])
def test_timestamp_zones(zone, fmt, expected):
    assert timefmt.format_timestamp(fmt, zone, WHEN) == expected


def test_dst_is_automatic():
    summer = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.timezone.utc)
    assert timefmt.offset_text("Europe/London", summer) == "UTC+01:00"
    assert timefmt.offset_text("Europe/London", WHEN) == "UTC+00:00"


def test_zone_list_and_labels():
    zones = timefmt.all_zones()
    assert zones[:3] == ("UTC", "System", "Asia/Kolkata") and len(zones) > 300
    assert timefmt.label("Asia/Kolkata", WHEN) == "Kolkata (India) - Asia/Kolkata (UTC+05:30)"
    assert timefmt.resolve("Nowhere/Land") is dt.timezone.utc


def test_legacy_settings_migrate(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"timestamp_format": "Local 12h"}))
    s = config.load_settings(p)
    assert (s.timestamp_format, s.timestamp_zone) == ("hh:mm:ss AM/PM (12 h)", "System")
    p.write_text(json.dumps({"timestamp_format": "UTC ISO-8601", "timestamp_zone": "Asia/Kolkata"}))
    s = config.load_settings(p)
    assert (s.timestamp_format, s.timestamp_zone) == ("ISO-8601 date + time", "Asia/Kolkata")


def test_rx_and_tx_windows_use_chosen_zone(window, mock_serial):
    from test_tune_swr import IcomRadio
    from morsemate.deepcw import DecodeUpdate
    from morsemate.rig.factory import create_rig
    window.s.timestamp_zone = "Asia/Kolkata"
    window.s.timestamp_format = "HH:MM:SS (24 h)"
    window._on_text(DecodeUpdate("CQ DE VU3INI", "", 1.0, 10))
    assert " IST] CQ DE VU3INI" in window.rx.toPlainText()
    window.rig = create_rig("IC-7300", "Native (pyserial)", "COM9", 115200, 0x94, transport=mock_serial(IcomRadio()))
    try:
        window.transmit("TEST")
        assert " IST] TEST" in window.tx_log.toPlainText()
        window.s.timestamp_tx = False
        window.transmit("NOSTAMP")
        assert window.tx_log.toPlainText().splitlines()[-1] == "NOSTAMP"
    finally:
        window.rig.driver.abort_cw()
        window.rig.close()
        window.rig = None
    window._tick()
    assert window.local_lbl.text().startswith("IST ")


def test_settings_zone_picker(qtbot):
    from morsemate.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(config.Settings())
    qtbot.addWidget(d)
    d.tz.setCurrentIndex(d.tz.findData("Asia/Kolkata"))
    d.tsfmt.setCurrentIndex(d.tsfmt.findData("hh:mm:ss AM/PM (12 h)"))
    assert "IST" in d.ts_preview.text() and ("AM" in d.ts_preview.text() or "PM" in d.ts_preview.text())
    d.ts_tx.setChecked(False)
    r = d.result_settings()
    assert (r.timestamp_zone, r.timestamp_format, r.timestamp_tx) == ("Asia/Kolkata", "hh:mm:ss AM/PM (12 h)", False)
    d.tz.setEditText("UTC+05:30")            # typed fixed offset is accepted too
    assert d._zone() == "UTC+05:30"
    assert d.tz.completer().filterMode() == Qt.MatchContains


# ================================================================== 2. macros
def test_macro_editor_edits_preview_and_saves(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from morsemate.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(config.Settings(), preview_values={"{MYCALL}": "VU3INI", "{HISCALL}": "W1AW"})
    qtbot.addWidget(d)
    d.select_macro(4)
    assert d.tabs.tabText(d.tabs.currentIndex()).startswith("Macros") and d.macro_key.text() == "F5"
    d.macro_label.setText("Greet")
    d.macro_label.textEdited.emit("Greet")
    d.macro_text.clear()
    qtbot.keyClicks(d.macro_text, "GM")
    d._insert_tag("{HISCALL}")
    assert d.macro_text.toPlainText() == "GM {HISCALL} "
    assert d.macro_preview.text() == "GM W1AW"
    r = d.result_settings()
    assert r.macros[4] == ["Greet", "GM {HISCALL}"]
    d.select_macro(4)                          # reloaded macro: a tag click appends at the end
    d._insert_tag("K")
    assert d.macro_text.toPlainText() == "GM {HISCALL} K "
    d.macro_text.setPlainText("GM {HISCALL}")
    out = tmp_path / "m.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    d._export_macros()
    assert json.loads(out.read_text())[4] == ["Greet", "GM {HISCALL}"]
    d._reset_macro()
    assert d.result_settings().macros[4] == list(config.DEFAULT_MACROS[4])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(out), ""))
    d._import_macros()
    assert d.result_settings().macros[4] == ["Greet", "GM {HISCALL}"]


def test_macro_buttons_update_after_settings(window, monkeypatch):
    from morsemate.ui import settings_dialog
    seen = {}

    class FakeDialog:
        def __init__(self, s, hw, parent, preview):
            self.s = s
            seen["preview"] = preview

        def select_macro(self, row):
            seen["row"] = row

        def exec(self):
            return True

        def result_settings(self):
            self.s.macros[2] = ["Hello", "HELLO {HISCALL}"]
            return self.s
    monkeypatch.setattr("morsemate.ui.main_window.SettingsDialog", FakeDialog)
    window.open_settings(macro_row=2)
    assert seen["row"] == 2 and seen["preview"]["{HISCALL}"] == "W1AW"
    assert window.macro_btns[2].text() == "F3 Hello"
    assert settings_dialog is not None


# ================================================================== 3. (i) icons
def _hover(qtbot, icon):
    QApplication.sendEvent(icon, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))


def _leave(icon):
    QApplication.sendEvent(icon, QEvent(QEvent.Leave))


def test_filter_has_info_icon_with_fil_explanations(window, qtbot):
    from morsemate.ui.info import InfoIcon
    icons = {i.key: i for i in window.findChildren(InfoIcon)}
    f = icons["filter"]
    for word in ("FIL1", "FIL2", "FIL3", "1.2 kHz", "500 Hz", "250 Hz"):
        assert word in f.body
    _hover(qtbot, f)
    assert f.popup.isVisible() and "FIL1" in f.popup.label.text()
    _leave(f)
    assert not f.popup.isVisible()            # disappears the moment the mouse leaves


def test_every_main_control_has_an_icon(window):
    from morsemate.ui.info import INFO, InfoIcon
    keys = {i.key for i in window.findChildren(InfoIcon)}
    expected = {"rig", "com", "refresh", "audio_in", "connect", "vfo", "freq", "mode", "filter", "wpm", "bkin",
                "pitch", "tune", "swr", "abort", "start_rx", "autotune", "bw", "marker", "model", "nr", "level",
                "snr", "conf", "open_wav", "rec", "rx_pane", "rx_find", "rx_filter", "rx_export", "tx_log", "live",
                "edit_macros", "tx_input", "macros", "log_call", "log_rst", "log_name", "log_qth", "log_note",
                "log_btn", "theme", "settings", "updates", "compute", "rx_wpm", "cat", "clock"}
    assert expected <= keys, expected - keys
    assert all(k in INFO for k in keys)
    assert all(i.body for i in window.findChildren(InfoIcon))


def test_every_settings_row_has_an_icon(qtbot):
    from morsemate.ui.info import InfoIcon
    from morsemate.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(config.Settings())
    qtbot.addWidget(d)
    missing = []
    for t in range(d.tabs.count()):
        form = d.tabs.widget(t).layout()
        if not isinstance(form, QFormLayout):
            continue
        for r in range(form.rowCount()):
            lab = form.itemAt(r, QFormLayout.LabelRole)
            fld = form.itemAt(r, QFormLayout.FieldRole) or form.itemAt(r, QFormLayout.SpanningRole)
            text = lab.widget().text() if lab and lab.widget() else ""
            w = fld.widget() if fld else None
            if w is not None and w.objectName() in ("Subtle",) or (w is not None and type(w).__name__ == "QLabel"
                                                                   and not text):
                continue          # descriptive notes, not settings
            has = (w is not None and w.findChildren(InfoIcon)) or \
                  (fld is not None and fld.layout() is not None and any(
                      isinstance(fld.layout().itemAt(i).widget(), InfoIcon) for i in range(fld.layout().count())))
            if not has:
                missing.append((d.tabs.tabText(t), text))
    assert not missing, missing
    assert len(d.findChildren(InfoIcon)) >= 60


def test_icon_popup_hides_when_icon_hidden(window, qtbot):
    from morsemate.ui.info import InfoIcon
    icon = next(i for i in window.findChildren(InfoIcon) if i.key == "tune")
    _hover(qtbot, icon)
    assert icon.popup.isVisible()
    window.hide()
    assert not icon.popup.isVisible()


# ================================================================== 4. updater
REPO = "hamvu3ini/VU3INI-MorseMate"


def make_fetch(release=None, main_version="9.9.9", fail=False):
    def fetch(url, timeout=20):
        if fail:
            raise OSError("no network")
        if url.endswith("/releases/latest"):
            if release is None:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return json.dumps(release).encode()
        if url.endswith("/main/version.json"):
            return json.dumps({"version": main_version}).encode()
        raise AssertionError(url)
    return fetch


def release(tag="v1.2.0", assets=None):
    return {"tag_name": tag, "body": "* New things", "html_url": f"https://github.com/{REPO}/releases/tag/{tag}",
            "zipball_url": f"https://api.github.com/repos/{REPO}/zipball/{tag}", "assets": assets or []}


def test_check_release_with_installer():
    asset = {"name": "VU3INI_MorseMate_v1.2.0.zip", "browser_download_url": "https://x/a.zip", "size": 10,
             "digest": "sha256:" + "0" * 64}
    info = updater.check_software(REPO, fetch=make_fetch(release(assets=[asset])), kind="installer")
    assert info.available and info.latest == "1.2.0" and info.can_install
    assert info.installer.name == "VU3INI_MorseMate_v1.2.0.zip" and info.installer.digest.startswith("sha256:")
    assert "1.2.0 is available" in info.summary()


def test_installer_copy_without_installer_asset():
    info = updater.check_software(REPO, fetch=make_fetch(release()), kind="installer")
    assert info.available and not info.can_install and "no installer attached" in info.summary()
    src = updater.check_software(REPO, fetch=make_fetch(release()), kind="source")
    assert src.can_install and src.source_url.endswith("/zipball/v1.2.0")


def test_no_release_falls_back_to_main_branch():
    info = updater.check_software(REPO, fetch=make_fetch(None, "1.3.0"), kind="source")
    assert info.latest == "1.3.0" and not info.from_release and info.source_url.endswith("/heads/main.zip")
    assert info.can_install


def test_offline_and_network_errors():
    assert "offline" in updater.check_software(REPO, offline_lock=True).summary()
    info = updater.check_software(REPO, fetch=make_fetch(fail=True))
    assert info.error and not info.can_install and "cannot reach GitHub" in info.summary()


def test_up_to_date():
    info = updater.check_software(REPO, fetch=make_fetch(release("v0.9.0")), kind="source")
    assert not info.available and "up to date" in info.summary()
    assert updater.is_newer("1.10.0", "1.9.9") and not updater.is_newer("v1.0.0", "1.0.0")


def _installer_zip(tmp_path, tamper=False):
    setup = b"MZ fake setup program"
    digest = hashlib.sha256(setup if not tamper else b"other").hexdigest()
    p = tmp_path / "VU3INI_MorseMate_v1.2.0.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("VU3INI_MorseMate_Setup_v1.2.0.exe", setup)
        z.writestr("SHA256SUMS.txt", f"{digest}  VU3INI_MorseMate_Setup_v1.2.0.exe\n")
    return p


def test_prepare_installer_verifies_checksums(tmp_path):
    exe = updater.prepare_installer(_installer_zip(tmp_path), tmp_path / "w")
    assert exe.name == "VU3INI_MorseMate_Setup_v1.2.0.exe" and exe.read_bytes().startswith(b"MZ")
    bad = tmp_path / "bad"
    bad.mkdir()
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.prepare_installer(_installer_zip(bad, tamper=True), bad / "w")


def test_verify_digest(tmp_path):
    f = tmp_path / "f.bin"
    f.write_bytes(b"abc")
    good = "sha256:" + hashlib.sha256(b"abc").hexdigest()
    assert updater.verify_digest(f, good) and updater.verify_digest(f, "")
    assert not updater.verify_digest(f, "sha256:" + "1" * 64)


def test_installer_update_end_to_end(tmp_path, monkeypatch):
    z = _installer_zip(tmp_path)
    launched = []
    monkeypatch.setattr(updater, "launch_installer", lambda p: launched.append(p))
    info = updater.UpdateInfo(latest="1.2.0", tag="v1.2.0", kind="installer",
                              installer=updater.Asset(z.name, z.as_uri(), z.stat().st_size,
                                                      "sha256:" + updater.sha256(z)))
    msg = updater.apply_update(info, workdir=tmp_path / "dl")
    assert launched and launched[0].name == "VU3INI_MorseMate_Setup_v1.2.0.exe" and "restart" in msg
    info.installer.digest = "sha256:" + "f" * 64
    with pytest.raises(updater.UpdateError, match="digest"):
        updater.apply_update(info, workdir=tmp_path / "dl2")


def _source_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr("hamvu3ini-VU3INI-MorseMate-abc123/" + name, data)
    return buf.getvalue()


def test_source_update_keeps_protected_folders(tmp_path):
    root = tmp_path / "app"
    (root / "src" / "morsemate").mkdir(parents=True)
    (root / "src" / "morsemate" / "app.py").write_text("old")
    (root / "src" / "morsemate" / "same.py").write_text("same")
    (root / ".venv").mkdir()
    (root / ".venv" / "keep.txt").write_text("venv")
    (root / "version.json").write_text('{"version": "1.1.0"}')
    data = _source_zip({"version.json": b'{"version": "1.2.0"}', "src/morsemate/app.py": b"new",
                        "src/morsemate/same.py": b"same", "src/morsemate/added.py": b"added",
                        ".venv/keep.txt": b"HACKED", "src/morsemate/__pycache__/x.pyc": b"junk"})
    written = updater.apply_source_archive(data, root)
    assert sorted(written) == ["src/morsemate/added.py", "src/morsemate/app.py", "version.json"]
    assert (root / "src/morsemate/app.py").read_text() == "new"
    assert (root / ".venv/keep.txt").read_text() == "venv"
    assert not (root / "src/morsemate/__pycache__").exists()


def test_source_update_rejects_unsafe_or_foreign_archives(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("top/version.json", b"{}")
        z.writestr("top/src/morsemate/a.py", b"x")
        z.writestr("top/../../evil.txt", b"x")
    with pytest.raises(updater.UpdateError, match="unsafe"):
        updater.apply_source_archive(buf.getvalue(), root)
    with pytest.raises(updater.UpdateError, match="does not look like"):
        updater.apply_source_archive(_source_zip({"README.md": b"hi"}), root)


def test_source_update_end_to_end(tmp_path):
    root = tmp_path / "app"
    (root / "src" / "morsemate").mkdir(parents=True)
    zf = tmp_path / "src.zip"
    zf.write_bytes(_source_zip({"version.json": b'{"version": "1.2.0"}', "src/morsemate/app.py": b"new"}))
    info = updater.UpdateInfo(latest="1.2.0", tag="v1.2.0", kind="source", source_url=zf.as_uri())
    msg = updater.apply_update(info, workdir=tmp_path / "dl", root=root)
    assert "Updated 2 file(s) to version 1.2.0" in msg
    assert json.loads((root / "version.json").read_text())["version"] == "1.2.0"


def test_download_progress_and_cancel(tmp_path):
    src = tmp_path / "big.bin"
    src.write_bytes(b"x" * 300_000)
    seen = []
    updater.download(src.as_uri(), tmp_path / "out.bin", lambda d, t: seen.append((d, t)))
    assert (tmp_path / "out.bin").stat().st_size == 300_000 and seen[-1][0] == 300_000
    ev = threading.Event()
    ev.set()
    with pytest.raises(updater.UpdateError, match="cancelled"):
        updater.download(src.as_uri(), tmp_path / "out2.bin", cancel=ev)


def test_install_kind_detection(tmp_path, monkeypatch):
    import sys
    assert updater.install_kind(tmp_path) == "source"
    (tmp_path / ".git").mkdir()
    assert updater.install_kind(tmp_path) in ("git", "source")   # 'git' when git is installed
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert updater.install_kind(tmp_path) == "installer"


def test_update_dialog_flow(qtbot, tmp_path, monkeypatch):
    from morsemate.ui.update_dialog import UpdateDialog, needs_daily_check
    zf = tmp_path / "src.zip"
    zf.write_bytes(_source_zip({"version.json": b'{"version": "1.2.0"}', "src/morsemate/x.py": b"x"}))
    rel = release(assets=[])
    rel["zipball_url"] = zf.as_uri()
    applied = {}
    monkeypatch.setattr(updater, "apply_source_archive", lambda p, root=None: applied.setdefault("p", p) and ["x"])
    monkeypatch.setattr(updater, "install_kind", lambda root=None: "source")
    d = UpdateDialog(REPO, False, fetch=make_fetch(rel))
    qtbot.addWidget(d)
    qtbot.waitUntil(lambda: d.info is not None, timeout=3000)
    assert "1.2.0 is available" in d.headline.text() and d.install_btn.isEnabled()
    assert "New things" in d.notes.toPlainText()
    d.start_install()
    qtbot.waitUntil(lambda: d.installed, timeout=5000)
    assert "Restart" in d.install_btn.text() and applied
    assert needs_daily_check("") and not needs_daily_check(dt.datetime.now(dt.timezone.utc).isoformat())


def test_main_window_shows_available_update(window):
    info = updater.UpdateInfo(latest="9.0.0", tag="v9.0.0", kind="source", source_url="x")
    window._on_update_info(info)
    assert "9.0.0" in window.update_btn.text() and "9.0.0 is available" in window.banner.text()
    assert window.s.last_update_check
    window.s.skipped_version = "9.1.0"
    window._on_update_info(updater.UpdateInfo(latest="9.1.0", kind="source", source_url="x"))
    assert "9.1.0" not in window.update_btn.text()


def test_update_cli(monkeypatch, capsys):
    monkeypatch.setattr(updater, "check_software",
                        lambda *a, **k: updater.UpdateInfo(latest="0.0.1", tag="v0.0.1", kind="source"))
    assert updater.cli() == 0
    assert "up to date" in capsys.readouterr().out
