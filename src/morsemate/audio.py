"""Audio device enumeration, live capture, monitor output, WAV file source and recorder."""
from __future__ import annotations

import queue
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

HOST_APIS = ("Windows WASAPI", "Windows DirectSound", "MME", "Windows WDM-KS")


def _sd():
    import sounddevice as sd
    return sd


@dataclass
class AudioDevice:
    index: int
    name: str
    host_api: str
    max_in: int
    max_out: int
    default_rate: float

    def label(self) -> str:
        return f"{self.name} ({self.host_api})"


def list_devices(host_api: str | None = None) -> list[AudioDevice]:
    try:
        sd = _sd()
        apis = sd.query_hostapis()
        out = []
        for i, d in enumerate(sd.query_devices()):
            api = apis[d["hostapi"]]["name"]
            if host_api and api != host_api:
                continue
            out.append(AudioDevice(i, d["name"], api, d["max_input_channels"], d["max_output_channels"],
                                   d["default_samplerate"]))
        return out
    except Exception:  # noqa: BLE001 - PortAudio missing / no devices
        return []


def host_apis() -> list[str]:
    try:
        return [a["name"] for a in _sd().query_hostapis()]
    except Exception:  # noqa: BLE001
        return list(HOST_APIS)


def find_device(label: str, want_input: bool) -> int | None:
    for d in list_devices():
        if d.label() == label and ((d.max_in > 0) if want_input else (d.max_out > 0)):
            return d.index
    # prefer radio codecs when nothing chosen
    if not label:
        for d in list_devices():
            n = d.name.lower()
            if ("usb audio codec" in n or "usb audio device" in n) and ((d.max_in if want_input else d.max_out) > 0):
                return d.index
    return None


class LiveInput:
    """sounddevice InputStream feeding a queue of float32 mono blocks."""

    def __init__(self, device: int | None, sample_rate: int, block: int = 1024) -> None:
        self.q: queue.Queue = queue.Queue(maxsize=400)
        self.sample_rate = sample_rate
        self.overflows = 0
        sd = _sd()
        self.stream = sd.InputStream(device=device, channels=1, samplerate=sample_rate, blocksize=block,
                                     dtype="float32", callback=self._cb, latency="low")

    def _cb(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        if status and status.input_overflow:
            self.overflows += 1
        try:
            self.q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            self.overflows += 1

    def start(self) -> None:
        self.stream.start()

    def stop(self) -> None:
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:  # noqa: BLE001
            pass

    def read(self, timeout: float = 0.2) -> np.ndarray | None:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None


class FileInput:
    """Plays a WAV file into the engine in (approximately) real time or as fast as possible."""

    def __init__(self, path: Path, realtime: bool = True, block: int = 1024) -> None:
        self.sample_rate, self.audio = read_wav(path)
        self.realtime = realtime
        self.block = block
        self.pos = 0
        self._t0 = None

    def start(self) -> None:
        self._t0 = time.monotonic()

    def stop(self) -> None:
        self.pos = len(self.audio)

    @property
    def finished(self) -> bool:
        return self.pos >= len(self.audio)

    def read(self, timeout: float = 0.2) -> np.ndarray | None:
        if self.finished:
            time.sleep(min(timeout, 0.05))
            return None
        if self.realtime and self._t0 is not None:
            due = self._t0 + self.pos / self.sample_rate
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(min(wait, timeout))
        blk = self.audio[self.pos:self.pos + self.block]
        self.pos += len(blk)
        return blk


class MonitorOutput:
    """Plays processed (e.g. denoised) audio to an output device."""

    def __init__(self, device: int | None, sample_rate: int) -> None:
        sd = _sd()
        self.buf = np.zeros(0, np.float32)
        self.lock = threading.Lock()
        self.stream = sd.OutputStream(device=device, channels=1, samplerate=sample_rate, dtype="float32",
                                      callback=self._cb, latency="low")
        self.stream.start()

    def _cb(self, outdata, frames, time_info, status) -> None:  # noqa: ARG002
        with self.lock:
            n = min(frames, len(self.buf))
            outdata[:n, 0] = self.buf[:n]
            outdata[n:, 0] = 0
            self.buf = self.buf[n:]

    def write(self, x: np.ndarray) -> None:
        with self.lock:
            self.buf = np.concatenate([self.buf, x.astype(np.float32)])[-48000:]

    def close(self) -> None:
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:  # noqa: BLE001
            pass


def read_wav(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width == 1:
        a = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif width == 2:
        a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        a = v.astype(np.float32) / (1 << 23)
    elif width == 4:
        a = np.frombuffer(raw, "<i4").astype(np.float32) / 2**31
    else:
        raise ValueError(f"Unsupported WAV sample width {width}")
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return rate, a.astype(np.float32)


def write_wav(path: Path, rate: int, audio: np.ndarray) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


class WavRecorder:
    def __init__(self, path: Path, rate: int) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = Path(path)
        self.w = wave.open(str(path), "wb")
        self.w.setnchannels(1)
        self.w.setsampwidth(2)
        self.w.setframerate(rate)
        self.lock = threading.Lock()

    def write(self, x: np.ndarray) -> None:
        with self.lock:
            if self.w:
                self.w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())

    def close(self) -> None:
        with self.lock:
            if self.w:
                self.w.close()
                self.w = None
