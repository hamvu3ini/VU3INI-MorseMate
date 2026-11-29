# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for VU3INI MorseMate (onedir build; Inno Setup packs it into the installer).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH)
IS_WIN = sys.platform == "win32"

datas = [
    (str(ROOT / "version.json"), "."),
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "models"), "models"),
    (str(ROOT / "src" / "morsemate" / "locales"), "morsemate/locales"),
]
binaries = []
if IS_WIN:
    hamlib = ROOT / "bin" / "hamlib"
    for f in hamlib.iterdir():
        dest = "bin/hamlib"
        if f.suffix.lower() in (".exe", ".dll"):
            binaries.append((str(f), dest))
        else:
            datas.append((str(f), dest))
    binaries.append((str(ROOT / "bin" / "hamnoise" / "hamnoise.dll"), "bin/hamnoise"))
else:
    binaries.append((str(ROOT / "bin" / "hamnoise" / "libhamnoise.so"), "bin/hamnoise"))
datas.append((str(ROOT / "bin" / "hamnoise" / "LICENSE-HamNoise.txt"), "bin/hamnoise"))

# onnxruntime (CPU or GPU flavour) + optional NVIDIA CUDA/cuDNN runtime wheels
# IANA time-zone database for the timestamp zone picker (Windows has none built in)
datas += collect_data_files("tzdata")
binaries += collect_dynamic_libs("onnxruntime")
datas += collect_data_files("onnxruntime")
for pkg in ("nvidia.cuda_runtime", "nvidia.cublas", "nvidia.cudnn", "nvidia.cufft", "nvidia.curand",
            "nvidia.cuda_nvrtc", "nvidia.nvjitlink"):
    try:
        for src, dst in collect_dynamic_libs(pkg):
            binaries.append((src, dst))
    except Exception:  # package not installed in CPU builds
        pass
# PortAudio DLL ships inside the Windows sounddevice wheel as the _sounddevice_data package
import importlib.util
if importlib.util.find_spec("_sounddevice_data") is not None:
    binaries += collect_dynamic_libs("_sounddevice_data")
    datas += collect_data_files("_sounddevice_data")

a = Analysis(
    [str(ROOT / "morsemate_launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=["onnxruntime", "serial.tools.list_ports", "sounddevice", "_sounddevice", "tzdata", "zoneinfo"],
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore",
              "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VU3INI MorseMate",
    icon=str(ROOT / "assets" / "morsemate.ico"),
    console=False,
    disable_windowed_traceback=False,
    version=str(ROOT / "build" / "file_version_info.txt") if (ROOT / "build" / "file_version_info.txt").exists() else None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="VU3INI MorseMate")
