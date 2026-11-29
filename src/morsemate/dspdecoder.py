"""Lightweight DSP CW decoder (ggmorse-style Goertzel tone tracker).

Works on the band-limited, frequency-shifted channel audio (tone at
``tone_hz``). Uses an adaptive envelope threshold with hysteresis, an
adaptive dit-length estimate and the standard 1:3:7 timing ratios.
"""
from __future__ import annotations

import numpy as np

from .deepcw import DecodeUpdate
from .morse import decode_elements


class GoertzelDecoder:
    def __init__(self, sample_rate: int = 3200, tone_hz: float = 800.0, block_ms: float = 4.0,
                 initial_wpm: float = 20.0, wabun: bool = False) -> None:
        self.fs = sample_rate
        self.tone = tone_hz
        self.block = max(4, int(sample_rate * block_ms / 1000))
        self.dt = self.block / sample_rate
        self.wabun = wabun
        t = np.arange(self.block) / sample_rate
        self.ref = np.exp(-2j * np.pi * tone_hz * t)
        self.initial_wpm = initial_wpm
        self.reset()

    def reset(self) -> None:
        self.buf = np.zeros(0, np.float32)
        self.noise = 1e-4
        self.signal = 1e-3
        self.keyed = False
        self.run = 0            # blocks in current state
        self.dit = 1.2 / self.initial_wpm
        self.dot_len = self.dit
        self.dash_len = 3 * self.dit
        self.code = ""
        self.word_pending = False
        self.transcript = ""
        self.snr_db = float("nan")

    @property
    def wpm(self) -> float:
        return 1.2 / self.dit

    def _mark_end(self, dur: float) -> None:
        if dur < max(0.012, 0.3 * self.dit):          # glitch / noise spike
            return
        # Two-cluster tracking of dot and dash lengths; boundary at their geometric mean.
        threshold = float(np.sqrt(self.dot_len * self.dash_len))
        if dur < threshold:
            self.code += "."
            self.dot_len = 0.7 * self.dot_len + 0.3 * dur
            if self.dash_len < 2.2 * self.dot_len:
                self.dash_len = 3.0 * self.dot_len
        else:
            self.code += "-"
            self.dash_len = 0.7 * self.dash_len + 0.3 * dur
            if self.dot_len > self.dash_len / 2.2:
                self.dot_len = self.dash_len / 3.0
        self.dot_len = float(np.clip(self.dot_len, 1.2 / 60, 1.2 / 5))
        self.dash_len = float(np.clip(self.dash_len, 2.2 * self.dot_len, 4.5 * self.dot_len))
        self.dit = (self.dot_len + self.dash_len / 3.0) / 2.0

    def _emit_char(self) -> str:
        if not self.code:
            return ""
        ch = decode_elements(self.code, self.wabun)
        self.code = ""
        return ch

    def push(self, samples: np.ndarray) -> list[DecodeUpdate]:
        self.buf = np.concatenate([self.buf, np.asarray(samples, np.float32)])
        n = len(self.buf) // self.block
        if n == 0:
            return []
        frames = self.buf[:n * self.block].reshape(n, self.block)
        self.buf = self.buf[n * self.block:]
        mags = np.abs(frames @ self.ref) / self.block
        out = ""
        for m in mags:
            m = float(m)
            if m > self.signal:
                self.signal = 0.7 * self.signal + 0.3 * m
            else:
                self.signal = 0.999 * self.signal + 0.001 * m
            if m < self.noise or not self.keyed:
                self.noise = 0.995 * self.noise + 0.005 * m if m >= self.noise else 0.9 * self.noise + 0.1 * m
            hi = self.noise + 0.55 * (self.signal - self.noise)
            lo = self.noise + 0.40 * (self.signal - self.noise)
            snr_ok = self.signal > 3.0 * self.noise
            new_keyed = (m > hi if not self.keyed else m > lo) and snr_ok
            if new_keyed != self.keyed:
                dur = self.run * self.dt
                if self.keyed:
                    self._mark_end(dur)
                self.keyed = new_keyed
                self.run = 0
                if new_keyed and self.word_pending:
                    out += " "
                    self.word_pending = False
            self.run += 1
            if not self.keyed:
                gap = self.run * self.dt
                if self.code and gap > 2.0 * self.dit:
                    out += self._emit_char()
                if gap > 5.0 * self.dit and self.transcript + out and not (self.transcript + out).endswith(" "):
                    self.word_pending = True
        if self.signal > 0 and self.noise > 0:
            self.snr_db = 20 * np.log10(self.signal / self.noise)
        self.transcript += out
        pending = decode_elements(self.code, self.wabun) if self.code else ""
        return [DecodeUpdate(committed=out, pending=pending, confidence=1.0, snr_db=float(self.snr_db))]

    def flush(self) -> DecodeUpdate:
        if self.keyed:
            self._mark_end(self.run * self.dt)
            self.keyed = False
        out = self._emit_char()
        self.transcript += out
        return DecodeUpdate(committed=out)
