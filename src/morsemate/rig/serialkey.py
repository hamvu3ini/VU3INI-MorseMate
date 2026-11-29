"""Software CW keying on a serial control line (DTR or RTS).

Used with the radio's second virtual COM port (IC-7300MK2 port B, Yaesu CP2105
"Standard" port, or the IC-7300's single port with USB SEND/KEYING menu set).
Timing uses a high-resolution busy-wait for the last millisecond so element
lengths stay accurate on Windows.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from ..morse import dit_seconds, text_to_elements


class LineKeyer:
    def __init__(self, port, line: str = "DTR", lead_ms: float = 0.0, tail_ms: float = 0.0,
                 ptt_setter: Callable[[bool], None] | None = None) -> None:
        self.port = port
        self.line = line.upper()
        self.lead = lead_ms / 1000.0
        self.tail = tail_ms / 1000.0
        self.ptt = ptt_setter
        self._abort = threading.Event()
        self.log: list[tuple[bool, float]] = []   # for tests: (state, timestamp)
        self._key(False)

    def _key(self, down: bool) -> None:
        if self.line == "RTS":
            self.port.rts = down
        else:
            self.port.dtr = down
        self.log.append((down, time.perf_counter()))

    def _wait(self, seconds: float) -> bool:
        end = time.perf_counter() + seconds
        while True:
            left = end - time.perf_counter()
            if left <= 0:
                return True
            if self._abort.is_set():
                return False
            if left > 0.002:
                time.sleep(min(left - 0.0015, 0.01))

    def abort(self) -> None:
        self._abort.set()
        self._key(False)
        if self.ptt:
            self.ptt(False)

    def send(self, text: str, wpm: float, on_char: Callable[[int], None] | None = None) -> bool:
        """Blocking send. Returns False if aborted."""
        self._abort.clear()
        dit = dit_seconds(wpm)
        if self.ptt:
            self.ptt(True)
        if self.lead and not self._wait(self.lead):
            return False
        chars = 0
        ok = True
        elements = text_to_elements(text)
        for down, units in elements:
            if self._abort.is_set():
                ok = False
                break
            self._key(down)
            if not self._wait(units * dit):
                ok = False
                break
            if not down and units >= 3 and on_char:
                chars += 1
                on_char(chars)
        self._key(False)
        if ok and self.tail:
            self._wait(self.tail)
        if self.ptt:
            self.ptt(False)
        return ok


class LineKeyerAdapter:
    """Adapts LineKeyer to the RigDriver CW API (used when keying method is DTR/RTS)."""

    def __init__(self, keyer: LineKeyer, wpm_getter: Callable[[], float]) -> None:
        self.keyer = keyer
        self.wpm_getter = wpm_getter
        self._lock = threading.Lock()
        self._queue: list[tuple[str, Callable | None, Callable | None]] = []
        self._event = threading.Event()
        self._stop = False
        self.busy = False
        threading.Thread(target=self._loop, daemon=True, name="line-keyer").start()

    def send_cw(self, text: str, on_progress=None, on_done=None) -> None:
        with self._lock:
            self._queue.append((text, on_progress, on_done))
        self._event.set()

    def abort_cw(self) -> None:
        with self._lock:
            pending = self._queue[:]
            self._queue.clear()
        self.keyer.abort()
        for _, _, done in pending:
            if done:
                done(False)

    def close(self) -> None:
        self._stop = True
        self.abort_cw()
        self._event.set()

    def _loop(self) -> None:
        while not self._stop:
            self._event.wait(0.25)
            self._event.clear()
            while True:
                with self._lock:
                    item = self._queue.pop(0) if self._queue else None
                if not item:
                    break
                text, prog, done = item
                self.busy = True
                ok = self.keyer.send(text, self.wpm_getter(), prog)
                self.busy = False
                if done:
                    done(ok)
