"""Application entry point: Terms-of-Use gate -> main window."""
from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog

from .config import load_settings
from .paths import assets_dir, user_data_dir
from .ui.logo import circular_logo
from .ui.splash import TermsSplash
from .ui.theme import stylesheet
from .version import APP_NAME, VERSION


def setup_logging() -> None:
    log_file = user_data_dir() / "morsemate.log"
    handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def create_app(argv: list[str] | None = None) -> QApplication:
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setOrganizationName("VU3INI")
    icon_file = assets_dir() / "morsemate.ico"
    app.setWindowIcon(QIcon(str(icon_file)) if icon_file.exists() else QIcon(circular_logo(256)))
    return app


def run_gate(app: QApplication) -> bool:
    """Show the 4"x3" Terms splash. The main window is never created unless the user agrees."""
    splash = TermsSplash()
    screen = app.primaryScreen()
    if screen:
        geo = screen.availableGeometry()
        splash.move(geo.center() - splash.rect().center())
    return splash.exec() == QDialog.Accepted


def selftest() -> int:
    """Headless check used by build_release.py on the frozen build: models, decoder, Hamlib, HamNoise."""
    import json

    from . import compute, deepcw, denoise, morse
    from .paths import find_model, hamlib_dir
    report = {}
    hw = compute.detect_hardware()
    report["providers"] = hw.providers
    cm = compute.ComputeManager("Auto", hardware=hw)
    text = "CQ DE VU3INI K"
    for name in ("model.onnx", "model_narrow.onnx"):
        info = deepcw.load_model_info(find_model(name))
        sess = cm.session(info.path, cm.plan().primary_gpu, name=name)
        out = deepcw.decode_audio(morse.synthesize(text, 25, 800, 3200, snr_db=6, seed=1), info.meta,
                                  sess.runner(info.meta["onnx_input_name"], info.meta["onnx_output_name"]))
        report[name] = {"decoded": out, "device": sess.device}
    report["hamnoise"] = denoise.make_denoiser(1.0).name
    report["rigctld"] = (hamlib_dir() / ("rigctld.exe" if os.name == "nt" else "rigctld")).exists()
    from . import timefmt
    report["timezones"] = len(timefmt.all_zones())
    report["kolkata"] = timefmt.offset_text("Asia/Kolkata")
    ok = all(report[n]["decoded"] == text for n in ("model.onnx", "model_narrow.onnx")) and \
        report["timezones"] > 300 and report["kolkata"] == "UTC+05:30"
    out = json.dumps(report, indent=2)
    target = os.environ.get("MORSEMATE_SELFTEST_OUT")   # windowed exe has no console
    if target:
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(out)
    elif sys.stdout:
        print(out)
    return 0 if ok else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    if "--update" in sys.argv:
        from .updater import cli
        return cli(assume_yes="--yes" in sys.argv)
    if os.name == "nt":
        try:  # taskbar grouping + own icon
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VU3INI.MorseMate")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    setup_logging()
    app = create_app()
    settings = load_settings()
    app.setStyleSheet(stylesheet(settings.theme))
    if not run_gate(app):
        return 0          # declined / closed: exit without ever showing the main window
    from .ui.main_window import MainWindow
    win = MainWindow(settings)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
