"""Resource and user-data path helpers (PyInstaller aware)."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_root() -> Path:
    """Folder holding assets/, models/, bin/ (source tree or frozen bundle)."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen)
    # src/morsemate/paths.py -> project root
    return Path(__file__).resolve().parents[2]


def resource(*parts: str) -> Path:
    return app_root().joinpath(*parts)


def assets_dir() -> Path:
    return resource("assets")


def models_dir() -> Path:
    return resource("models")


def hamlib_dir() -> Path:
    return resource("bin", "hamlib")


def hamnoise_dir() -> Path:
    return resource("bin", "hamnoise")


def locales_dir() -> Path:
    return Path(__file__).resolve().parent / "locales" if not getattr(sys, "_MEIPASS", None) \
        else resource("morsemate", "locales")


def user_data_dir() -> Path:
    """%APPDATA%\\VU3INI MorseMate on Windows, ~/.vu3ini_morsemate elsewhere.

    MORSEMATE_HOME overrides (used by the test-suite)."""
    override = os.environ.get("MORSEMATE_HOME")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home())) / "VU3INI MorseMate"
    else:
        base = Path.home() / ".vu3ini_morsemate"
    base.mkdir(parents=True, exist_ok=True)
    return base


def documents_dir() -> Path:
    base = Path.home() / "Documents" / "VU3INI MorseMate"
    if os.environ.get("MORSEMATE_HOME"):
        base = Path(os.environ["MORSEMATE_HOME"]) / "Documents"
    return base


def user_models_dir() -> Path:
    """Models downloaded by the online updater override bundled ones."""
    d = user_data_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_model(filename: str) -> Path:
    user = user_models_dir() / filename
    if user.exists():
        return user
    return models_dir() / filename
