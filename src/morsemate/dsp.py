"""Streaming DSP building blocks (numpy only).

Signal chain for one decode channel::

    device audio (fs) -> anti-alias LPF -> resample to 9600 Hz -> [HamNoise / spectral denoiser]
        -> Hilbert analytic signal -> frequency shift (marker -> model centre, e.g. 800 Hz)
        -> band-pass (user decode bandwidth) -> decimate x3 -> 3200 Hz -> DeepCW / Goertzel

Everything keeps filter state between blocks so arbitrary block sizes give
seamless output.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

WORK_RATE = 9600
MODEL_RATE = 3200


# --------------------------------------------------------------------------- FIR design
def lowpass_taps(cutoff_hz: float, fs: float, numtaps: int = 101) -> np.ndarray:
    numtaps |= 1
    n = np.arange(numtaps) - (numtaps - 1) / 2
    h = np.sinc(2 * cutoff_hz / fs * n) * (2 * cutoff_hz / fs)
    h *= np.blackman(numtaps)
    return (h / h.sum()).astype(np.float32)


def bandpass_taps(low_hz: float, high_hz: float, fs: float, numtaps: int = 255) -> np.ndarray:
    numtaps |= 1
    low_hz = max(1.0, low_hz)
    high_hz = min(fs / 2 - 1, high_hz)
    hp = lowpass_taps(high_hz, fs, numtaps).astype(np.float64)
    lp = lowpass_taps(low_hz, fs, numtaps).astype(np.float64)
    h = hp - lp
    centre = (low_hz + high_hz) / 2
    n = np.arange(numtaps)
    gain = abs(np.sum(h * np.exp(-2j * np.pi * centre / fs * n)))
    return (h / max(gain, 1e-9)).astype(np.float32)


def hilbert_taps(numtaps: int = 127) -> np.ndarray:
    """Type-III FIR Hilbert transformer (Blackman windowed)."""
    numtaps |= 1
    n = np.arange(numtaps) - (numtaps - 1) // 2
    h = np.zeros(numtaps)
    odd = n % 2 != 0
    h[odd] = 2.0 / (np.pi * n[odd])
    return (h * np.blackman(numtaps)).astype(np.float32)


class StreamingFIR:
    def __init__(self, taps: np.ndarray, dtype=np.float32) -> None:
        self.taps = np.asarray(taps, dtype)
        self.hist = np.zeros(len(self.taps) - 1, dtype)

    def reset(self) -> None:
        self.hist[:] = 0

    def process(self, x: np.ndarray) -> np.ndarray:
        if len(x) == 0:
            return x
        buf = np.concatenate([self.hist, x.astype(self.hist.dtype, copy=False)])
        y = np.convolve(buf, self.taps, mode="valid")
        self.hist = buf[len(buf) - len(self.hist):] if len(self.hist) else self.hist
        return y.astype(self.hist.dtype if self.hist.dtype != np.float64 else np.float32, copy=False)


class StreamingResampler:
    """Linear-interpolation resampler with fractional phase continuity."""

    def __init__(self, src_rate: float, dst_rate: float) -> None:
        self.src = float(src_rate)
        self.dst = float(dst_rate)
        self.step = self.src / self.dst
        self.pos = 0.0          # position of next output sample relative to buffer start
        self.last = np.zeros(1, np.float32)

    def reset(self) -> None:
        self.pos = 0.0
        self.last = np.zeros(1, np.float32)

    def process(self, x: np.ndarray) -> np.ndarray:
        if self.src == self.dst:
            return x.astype(np.float32, copy=False)
        buf = np.concatenate([self.last, x.astype(np.float32, copy=False)])
        n_avail = len(buf) - 1
        if n_avail <= 0:
            return np.zeros(0, np.float32)
        count = int(math.floor((n_avail - self.pos) / self.step)) + 1 if self.pos <= n_avail else 0
        if count <= 0:
            self.pos -= len(x)
            self.last = buf[-1:]
            return np.zeros(0, np.float32)
        positions = self.pos + self.step * np.arange(count)
        positions = positions[positions < n_avail]
        left = np.floor(positions).astype(np.int64)
        frac = (positions - left).astype(np.float32)
        y = buf[left] * (1 - frac) + buf[left + 1] * frac
        next_pos = (positions[-1] + self.step) if len(positions) else self.pos
        self.pos = next_pos - n_avail
        self.last = buf[-1:]
        return y.astype(np.float32)


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    """One-shot resample with anti-alias filter."""
    if src == dst:
        return x.astype(np.float32)
    if dst < src:
        x = np.convolve(x, lowpass_taps(0.45 * dst, src, 129), mode="same")
    return StreamingResampler(src, dst).process(np.asarray(x, np.float32))


class FrequencyShifter:
    """Single-sideband shift by ``shift_hz`` using a Hilbert transformer."""

    def __init__(self, fs: float, shift_hz: float = 0.0, numtaps: int = 127) -> None:
        self.fs = fs
        self.shift_hz = shift_hz
        self.hilbert = StreamingFIR(hilbert_taps(numtaps))
        delay = np.zeros(numtaps, np.float32)
        delay[(numtaps - 1) // 2] = 1.0
        self.delay = StreamingFIR(delay)
        self.phase = 0.0

    def reset(self) -> None:
        self.hilbert.reset()
        self.delay.reset()
        self.phase = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        if len(x) == 0:
            return x
        i = self.delay.process(x)
        q = self.hilbert.process(x)
        if self.shift_hz == 0.0:
            return i
        w = 2 * np.pi * self.shift_hz / self.fs
        ph = self.phase + w * np.arange(len(x))
        self.phase = float((ph[-1] + w) % (2 * np.pi))
        return (i * np.cos(ph) - q * np.sin(ph)).astype(np.float32)


# --------------------------------------------------------------------------- spectral denoiser
class SpectralDenoiser:
    """Lightweight noise-floor tracking spectral subtraction (fallback for HamNoise)."""

    def __init__(self, fs: int = WORK_RATE, n_fft: int = 256, level: float = 0.5) -> None:
        self.fs = fs
        self.n = n_fft
        self.hop = n_fft // 2
        self.win = np.sqrt(np.hanning(n_fft + 1)[:-1]).astype(np.float32)
        self.level = level
        self.noise = None
        self.inbuf = np.zeros(0, np.float32)
        self.ola = np.zeros(n_fft, np.float32)

    def reset(self) -> None:
        self.noise = None
        self.inbuf = np.zeros(0, np.float32)
        self.ola[:] = 0

    def process(self, x: np.ndarray) -> np.ndarray:
        self.inbuf = np.concatenate([self.inbuf, x.astype(np.float32)])
        out = []
        while len(self.inbuf) >= self.n:
            frame = self.inbuf[:self.n] * self.win
            spec = np.fft.rfft(frame)
            mag = np.abs(spec)
            if self.noise is None:
                self.noise = mag.copy()
            # minimum-statistics-ish tracker: fall fast, rise slowly
            self.noise = np.where(mag < self.noise, 0.7 * self.noise + 0.3 * mag, 0.995 * self.noise + 0.005 * mag)
            gain = np.clip(1.0 - (1.0 + 2.0 * self.level) * self.noise / np.maximum(mag, 1e-9), 0.05, 1.0)
            y = np.fft.irfft(spec * gain, n=self.n).astype(np.float32) * self.win
            self.ola += y
            out.append(self.ola[:self.hop].copy())
            self.ola = np.concatenate([self.ola[self.hop:], np.zeros(self.hop, np.float32)])
            self.inbuf = self.inbuf[self.hop:]
        return np.concatenate(out) if out else np.zeros(0, np.float32)


# --------------------------------------------------------------------------- decode channel
@dataclass
class ChannelConfig:
    marker_hz: float = 700.0         # where the wanted signal sits in receiver audio
    target_hz: float = 800.0         # model centre frequency
    bandwidth_hz: float = 250.0      # decode bandwidth 100..800


class DecodeChannel:
    """WORK_RATE audio -> shifted, band-limited MODEL_RATE audio."""

    def __init__(self, cfg: ChannelConfig) -> None:
        self.cfg = cfg
        self.shifter = FrequencyShifter(WORK_RATE)
        self.decim = StreamingFIR(lowpass_taps(1450, WORK_RATE, 63))
        self._phase = 0
        self.configure(cfg)

    def configure(self, cfg: ChannelConfig) -> None:
        self.cfg = cfg
        self.shifter.shift_hz = cfg.target_hz - cfg.marker_hz
        bw = float(np.clip(cfg.bandwidth_hz, 50, 1200))
        lo, hi = cfg.target_hz - bw / 2, cfg.target_hz + bw / 2
        self.bp = StreamingFIR(bandpass_taps(lo, hi, WORK_RATE, 301 if bw < 200 else 201))

    def reset(self) -> None:
        self.shifter.reset()
        self.bp.reset()
        self.decim.reset()
        self._phase = 0

    def process(self, x9600: np.ndarray) -> np.ndarray:
        y = self.bp.process(self.shifter.process(x9600))
        y = self.decim.process(y)
        out = y[(3 - self._phase) % 3::3]
        self._phase = (self._phase + len(y)) % 3
        return out.astype(np.float32)


class InputConditioner:
    """Device rate -> WORK_RATE (9600 Hz)."""

    def __init__(self, fs: int) -> None:
        self.fs = fs
        self.lpf = StreamingFIR(lowpass_taps(min(4000.0, 0.45 * fs), fs, 63)) if fs > WORK_RATE else None
        self.rs = StreamingResampler(fs, WORK_RATE)

    def process(self, x: np.ndarray) -> np.ndarray:
        if x.ndim > 1:
            x = x.mean(axis=1)
        x = x.astype(np.float32, copy=False)
        if self.lpf is not None:
            x = self.lpf.process(x)
        return self.rs.process(x)


# --------------------------------------------------------------------------- analysis
class WaterfallAnalyzer:
    """FFT magnitude rows (dB) over ``fmin..fmax`` at WORK_RATE."""

    def __init__(self, fs: int = WORK_RATE, n_fft: int = 2048, fmin: float = 200, fmax: float = 1500,
                 hop: int = 480) -> None:
        self.fs = fs
        self.n = n_fft
        self.hop = hop
        self.win = np.hanning(n_fft).astype(np.float32)
        self.freqs = np.fft.rfftfreq(n_fft, 1 / fs)
        self.lo = int(np.searchsorted(self.freqs, fmin))
        self.hi = int(np.searchsorted(self.freqs, fmax)) + 1
        self.buf = np.zeros(0, np.float32)
        self.avg = None

    @property
    def band_freqs(self) -> np.ndarray:
        return self.freqs[self.lo:self.hi]

    def process(self, x: np.ndarray) -> list[np.ndarray]:
        self.buf = np.concatenate([self.buf, x.astype(np.float32)])
        rows = []
        while len(self.buf) >= self.n:
            spec = np.abs(np.fft.rfft(self.buf[:self.n] * self.win))[self.lo:self.hi]
            db = 20 * np.log10(spec + 1e-9)
            self.avg = db if self.avg is None else 0.9 * self.avg + 0.1 * db
            rows.append(db.astype(np.float32))
            self.buf = self.buf[self.hop:]
        return rows

    def peak_near(self, hz: float, search_hz: float = 150.0) -> float:
        return autotune_peak(self.band_freqs, self.avg, hz, search_hz) if self.avg is not None else hz

    def strongest_peaks(self, k: int = 4, min_sep_hz: float = 80.0, min_snr_db: float = 8.0) -> list[float]:
        if self.avg is None:
            return []
        return find_peaks(self.band_freqs, self.avg, k, min_sep_hz, min_snr_db)


def autotune_peak(freqs: np.ndarray, power_db: np.ndarray, hz: float, search_hz: float = 150.0) -> float:
    mask = np.abs(freqs - hz) <= search_hz
    if not np.any(mask):
        return hz
    idx = np.where(mask)[0]
    k = int(idx[np.argmax(power_db[idx])])
    if 0 < k < len(power_db) - 1:   # parabolic interpolation
        a, b, c = power_db[k - 1], power_db[k], power_db[k + 1]
        denom = a - 2 * b + c
        offset = 0.5 * (a - c) / denom if denom != 0 else 0.0
        return float(freqs[k] + offset * (freqs[1] - freqs[0]))
    return float(freqs[k])


def find_peaks(freqs: np.ndarray, power_db: np.ndarray, k: int, min_sep_hz: float, min_snr_db: float) -> list[float]:
    floor = float(np.median(power_db))
    order = np.argsort(power_db)[::-1]
    picked: list[float] = []
    for i in order:
        if power_db[i] - floor < min_snr_db:
            break
        f = float(freqs[i])
        if all(abs(f - p) >= min_sep_hz for p in picked):
            picked.append(f)
        if len(picked) >= k:
            break
    return sorted(picked)


def tone_envelope(x: np.ndarray, fs: int, hz: float, block: int | None = None) -> tuple[np.ndarray, float]:
    """Goertzel-style magnitude envelope; returns (env, seconds_per_value)."""
    block = block or max(8, int(fs * 0.004))
    n = len(x) // block
    if n == 0:
        return np.zeros(0, np.float32), block / fs
    frames = x[:n * block].reshape(n, block)
    t = np.arange(block) / fs
    ref = np.exp(-2j * np.pi * hz * t)
    env = np.abs(frames @ ref) / block
    return env.astype(np.float32), block / fs


def estimate_wpm(x: np.ndarray, fs: int, hz: float) -> float | None:
    """Estimate sending speed from mark durations (dit ≈ shortest common mark)."""
    env, dt = tone_envelope(x, fs, hz)
    if len(env) < 20:
        return None
    lo, hi = np.percentile(env, 20), np.percentile(env, 98)
    if hi <= lo * 2.0:
        return None
    key = env > (lo + hi) / 2
    edges = np.diff(key.astype(np.int8))
    starts = np.where(edges == 1)[0]
    ends = np.where(edges == -1)[0]
    if len(starts) == 0 or len(ends) == 0:
        return None
    if ends[0] < starts[0]:
        ends = ends[1:]
    m = min(len(starts), len(ends))
    marks = (ends[:m] - starts[:m]) * dt
    marks = marks[marks > 0.015]
    if len(marks) < 4:
        return None
    short = np.sort(marks)
    dit = float(np.median(short[: max(2, len(short) // 2)]))
    longs = marks[marks > 2 * dit]
    if len(longs) >= 2:
        dit = (dit + float(np.median(longs)) / 3.0) / 2.0
    wpm = 1.2 / dit
    return float(np.clip(wpm, 5, 60))


def rms_db(x: np.ndarray) -> float:
    return 20 * math.log10(float(np.sqrt(np.mean(np.square(x)))) + 1e-12) if len(x) else -120.0
