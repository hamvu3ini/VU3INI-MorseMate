"""Common rig driver interface, profiles and the CW send queue."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from ..morse import duration_seconds


class RigError(Exception):
    pass


@dataclass(frozen=True)
class RigProfile:
    key: str
    name: str
    family: str                  # "icom" | "yaesu"
    hamlib_model: int
    civ_address: int = 0
    default_baud: int = 115200
    stop_bits: int = 1
    usb_vid_pid: tuple[str, ...] = ()
    cw_chunk: int = 30            # max chars per native CW command
    notes: str = ""


RIG_PROFILES: dict[str, RigProfile] = {
    "IC-7300": RigProfile("IC-7300", "Icom IC-7300", "icom", 3073, 0x94, 115200, 1, ("10C4:EA60",), 30,
                          "Single USB: CP210x COM port (CI-V) + USB Audio CODEC"),
    "IC-7300MK2": RigProfile("IC-7300MK2", "Icom IC-7300MK2", "icom", 3094, 0xB6, 115200, 1, ("10C4:EA70", "10C4:EA60"), 30,
                             "USB-C: two COM ports (A = CI-V, B = keying) + USB Audio CODEC"),
    "FTDX10": RigProfile("FTDX10", "Yaesu FTDX10", "yaesu", 1042, 0, 38400, 2, ("10C4:EA70",), 50,
                         "CP2105 dual UART: Enhanced = CAT, Standard = RTS/DTR keying + USB Audio"),
    "FT-710": RigProfile("FT-710", "Yaesu FT-710", "yaesu", 1049, 0, 38400, 1, ("10C4:EA70",), 50,
                         "CP2105 dual UART: Enhanced = CAT, Standard = RTS/DTR keying + USB Audio"),
}


@dataclass
class RigState:
    connected: bool = False
    freq_a: int = 0
    freq_b: int = 0
    vfo: str = "A"
    mode: str = "CW"
    filter: int = 1
    wpm: int = 20
    break_in: str = "Semi"      # Off | Semi | Full
    pitch: int = 600
    transmitting: bool = False
    radio_id: str = ""
    error: str = ""


class Transport(Protocol):
    def write(self, data: bytes) -> int: ...
    def read(self, size: int = 1) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


@dataclass
class CwJob:
    text: str
    on_progress: Callable[[int], None] | None = None   # chars sent so far
    on_done: Callable[[bool], None] | None = None       # True = completed, False = aborted


class CwSender:
    """Paces text chunks to a rig keyer so progress can be shown and ESC aborts quickly.

    ``send_chunk(chunk)`` must start the radio sending ``chunk`` and return at once;
    the sender waits for the computed Morse duration before issuing the next chunk."""

    def __init__(self, send_chunk: Callable[[str], None], abort: Callable[[], None],
                 wpm_getter: Callable[[], float], chunk_size: int = 24, lookahead: float = 0.15) -> None:
        self.send_chunk = send_chunk
        self.abort_cb = abort
        self.wpm_getter = wpm_getter
        self.chunk_size = chunk_size
        self.lookahead = lookahead
        self._queue: list[CwJob] = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._abort = threading.Event()
        self._stop = False
        self.busy = False
        self._thread = threading.Thread(target=self._loop, name="cw-sender", daemon=True)
        self._thread.start()

    @staticmethod
    def split(text: str, size: int) -> list[str]:
        words = text.split(" ")
        chunks: list[str] = []
        cur = ""
        for w in words:
            while len(w) > size:
                if cur:
                    chunks.append(cur)
                    cur = ""
                chunks.append(w[:size])
                w = w[size:]
            cand = (cur + " " + w) if cur else w
            if len(cand) + 1 <= size:
                cur = cand
            else:
                if cur:
                    chunks.append(cur + " ")
                cur = w
        if cur:
            chunks.append(cur)
        # keep word spacing between chunks
        return [c if i == len(chunks) - 1 or c.endswith(" ") else c + " " for i, c in enumerate(chunks)]

    def enqueue(self, job: CwJob) -> None:
        with self._lock:
            self._queue.append(job)
        self._abort.clear()
        self._wake.set()

    def abort(self) -> None:
        with self._lock:
            jobs = self._queue[:]
            self._queue.clear()
        self._abort.set()
        self._wake.set()
        try:
            self.abort_cb()
        finally:
            for j in jobs:
                if j.on_done:
                    j.on_done(False)

    def close(self) -> None:
        self._stop = True
        self.abort()

    def _sleep(self, seconds: float) -> bool:
        """Sleep unless aborted; returns False if aborted."""
        end = time.perf_counter() + seconds
        while True:
            left = end - time.perf_counter()
            if left <= 0:
                return True
            if self._abort.wait(min(left, 0.02)):
                return False

    def _loop(self) -> None:
        while not self._stop:
            self._wake.wait(0.25)
            self._wake.clear()
            while True:
                with self._lock:
                    job = self._queue.pop(0) if self._queue else None
                if job is None:
                    break
                self.busy = True
                sent = 0
                ok = True
                for chunk in self.split(job.text, self.chunk_size):
                    if self._abort.is_set():
                        ok = False
                        break
                    try:
                        self.send_chunk(chunk)
                    except Exception:  # noqa: BLE001
                        ok = False
                        break
                    dur = duration_seconds(chunk, max(5.0, float(self.wpm_getter())))
                    # report progress per character while the radio sends
                    per = dur / max(1, len(chunk))
                    for _ in chunk:
                        if not self._sleep(per * (1 - self.lookahead / max(1, len(chunk)))):
                            ok = False
                            break
                        sent += 1
                        if job.on_progress:
                            job.on_progress(sent)
                    if not ok:
                        break
                self.busy = False
                if job.on_done:
                    job.on_done(ok)
                if not ok:
                    self._abort.clear()


class RigDriver:
    """Base class. Concrete drivers implement the protocol specific bits."""

    profile: RigProfile

    def __init__(self, profile: RigProfile) -> None:
        self.profile = profile
        self.state = RigState()
        self.lock = threading.RLock()
        self.sender: CwSender | None = None

    # lifecycle
    def connect(self) -> None:
        raise NotImplementedError

    def disconnect(self) -> None:
        if self.sender:
            self.sender.close()
            self.sender = None
        self.state.connected = False

    # control
    def poll(self) -> RigState:
        raise NotImplementedError

    def set_freq(self, hz: int, vfo: str = "A") -> None:
        raise NotImplementedError

    def select_vfo(self, vfo: str) -> None:
        raise NotImplementedError

    def set_mode(self, mode: str, filt: int | None = None) -> None:
        raise NotImplementedError

    def set_filter(self, filt: int) -> None:
        self.set_mode(self.state.mode, filt)

    def set_wpm(self, wpm: int) -> None:
        raise NotImplementedError

    def set_break_in(self, mode: str) -> None:
        raise NotImplementedError

    def set_pitch(self, hz: int) -> None:
        raise NotImplementedError

    # CW
    def send_cw_chunk(self, text: str) -> None:
        raise NotImplementedError

    def stop_cw(self) -> None:
        raise NotImplementedError

    def start_sender(self) -> None:
        self.sender = CwSender(self.send_cw_chunk, self.stop_cw, lambda: self.state.wpm,
                               chunk_size=min(self.profile.cw_chunk, 24))

    def send_cw(self, text: str, on_progress=None, on_done=None) -> None:
        if not self.sender:
            raise RigError("Not connected")
        self.sender.enqueue(CwJob(text, on_progress, on_done))

    def abort_cw(self) -> None:
        if self.sender:
            self.sender.abort()
        else:
            self.stop_cw()

    # Tuner / SWR test (see rig/swr.py)
    def set_ptt(self, on: bool) -> None:
        raise NotImplementedError

    def read_swr(self) -> float:
        raise NotImplementedError

    def save_tx_state(self) -> dict:
        """Mode and RF power to restore after an SWR test."""
        raise NotImplementedError

    def prepare_carrier(self, power_w: int) -> None:
        """Switch to a mode that transmits a steady carrier and set test power."""
        raise NotImplementedError

    def restore_tx_state(self, saved: dict) -> None:
        raise NotImplementedError

    def tuner_start(self) -> None:
        raise NotImplementedError

    def tuner_stop(self) -> None:
        """Best effort: stop a running tune cycle."""

    def tuner_status(self) -> str | None:
        """'off' | 'on' | 'tuning', or None if the radio cannot report it."""
        return None
