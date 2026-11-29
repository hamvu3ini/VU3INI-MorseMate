"""Neural noise reduction (e04/HamNoise CW GRU model, MIT) with a spectral fallback.

HamNoise's C core is compiled into ``bin/hamnoise/hamnoise.dll`` (Windows) or
``libhamnoise.so`` (Linux) by ``third_party/hamnoise/hamnoise_shim.c``. It runs
at 9600 Hz with a 144-sample hop - exactly MorseMate's internal work rate.
"""
from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path

import numpy as np

from .dsp import WORK_RATE, SpectralDenoiser
from .paths import hamnoise_dir

log = logging.getLogger(__name__)


def _library_path() -> Path:
    name = "hamnoise.dll" if os.name == "nt" else "libhamnoise.so"
    return hamnoise_dir() / name


class HamNoiseDenoiser:
    def __init__(self, level: float = 1.0, lib_path: Path | None = None) -> None:
        path = Path(lib_path) if lib_path else _library_path()
        self.lib = ctypes.CDLL(str(path))
        self.lib.hn_create.restype = ctypes.c_void_p
        self.lib.hn_destroy.argtypes = [ctypes.c_void_p]
        self.lib.hn_reset.argtypes = [ctypes.c_void_p]
        self.lib.hn_process_hop.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float),
                                            ctypes.POINTER(ctypes.c_float)]
        self.lib.hn_process_hop.restype = ctypes.c_int
        self.hop = int(self.lib.hn_hop_length())
        self.rate = int(self.lib.hn_sample_rate())
        if self.rate != WORK_RATE:
            raise RuntimeError(f"HamNoise sample rate {self.rate} != {WORK_RATE}")
        self.handle = self.lib.hn_create()
        if not self.handle:
            raise MemoryError("hn_create failed")
        self.level = float(np.clip(level, 0.0, 1.0))
        self.buf = np.zeros(0, np.float32)
        self._dry = np.zeros(0, np.float32)
        self._out = np.zeros(self.hop, np.float32)
        self.name = "HamNoise neural (CW)"

    def reset(self) -> None:
        self.lib.hn_reset(self.handle)
        self.buf = np.zeros(0, np.float32)
        self._dry = np.zeros(0, np.float32)

    def process(self, x: np.ndarray) -> np.ndarray:
        self.buf = np.concatenate([self.buf, x.astype(np.float32)])
        out = []
        while len(self.buf) >= self.hop:
            hop_in = np.ascontiguousarray(self.buf[:self.hop])
            self.buf = self.buf[self.hop:]
            r = self.lib.hn_process_hop(self.handle, hop_in.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                                        self._out.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
            if r < 0:
                raise RuntimeError(f"HamNoise error {r}")
            self._dry = np.concatenate([self._dry, hop_in])
            if r == 1:
                wet = self._out.copy()
                # latency-align the dry path for blending
                dry = self._dry[:self.hop]
                self._dry = self._dry[self.hop:]
                out.append(self.level * wet + (1.0 - self.level) * dry)
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def __del__(self) -> None:
        try:
            if getattr(self, "handle", None):
                self.lib.hn_destroy(self.handle)
                self.handle = None
        except Exception:  # noqa: BLE001
            pass


class SpectralWrapper(SpectralDenoiser):
    def __init__(self, level: float) -> None:
        super().__init__(WORK_RATE, 256, level)
        self.name = "Spectral subtraction"


def make_denoiser(level: float, prefer_neural: bool = True):
    """Return a denoiser object with ``process`` and ``reset`` (level 0..1)."""
    if prefer_neural:
        try:
            return HamNoiseDenoiser(level)
        except (OSError, RuntimeError, AttributeError) as exc:
            log.warning("HamNoise unavailable (%s) - using spectral denoiser", exc)
    return SpectralWrapper(level)
