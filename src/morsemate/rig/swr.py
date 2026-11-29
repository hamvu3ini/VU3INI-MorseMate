"""Antenna tuner (TUNE) and low-power SWR test carrier, shared by all rig drivers.

SWR test sequence (every step is undone in ``finally`` even on error / abort):
  1. remember the current mode and RF power
  2. switch to RTTY (a keyed RTTY transmitter sends a steady mark carrier on both
     Icom and Yaesu - CW mode only transmits while the key is down)
  3. set RF power to the test level (default 10 W)
  4. key TX, sample the SWR meter every ~150 ms for the test time
     - unkey immediately if SWR exceeds the trip level or the user aborts (ESC)
  5. unkey, restore RF power and mode
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

# Raw meter value -> SWR. Points from Hamlib 4.7.2 (ic7300.c, ftdx10.h, ft710.h),
# which match the Icom CI-V reference (0=1.0, 48=1.5, 80=2.0, 120=3.0).
ICOM_SWR_CAL = [(0, 1.0), (48, 1.5), (80, 2.0), (120, 3.0), (240, 6.0)]
YAESU_SWR_CAL = [(0, 1.0), (26, 1.2), (52, 1.5), (89, 2.0), (126, 3.0), (173, 4.0), (236, 5.0), (255, 25.0)]


def raw_to_swr(raw: float, table: list[tuple[int, float]]) -> float:
    if raw <= table[0][0]:
        return table[0][1]
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if raw <= x1:
            return y0 + (y1 - y0) * (raw - x0) / (x1 - x0)
    return table[-1][1]


@dataclass
class SwrResult:
    samples: list[float] = field(default_factory=list)
    tripped: bool = False
    aborted: bool = False
    power_w: int = 0
    freq_hz: int = 0
    error: str = ""

    @property
    def max_swr(self) -> float:
        return max(self.samples) if self.samples else float("nan")

    @property
    def avg_swr(self) -> float:
        # skip the first sample: the meter needs a moment after key-down
        s = self.samples[1:] or self.samples
        return sum(s) / len(s) if s else float("nan")

    def summary(self) -> str:
        where = f" on {self.freq_hz / 1e6:.3f} MHz" if self.freq_hz else ""
        if self.error:
            return f"SWR test failed: {self.error}"
        if not self.samples:
            return "SWR test aborted before a reading was taken." if self.aborted else "No SWR reading."
        text = f"SWR {self.avg_swr:.2f}:1 (max {self.max_swr:.2f}) at {self.power_w} W{where}"
        if self.tripped:
            text += " - STOPPED: SWR above the safety limit"
        elif self.aborted:
            text += " - aborted"
        return text


class TxTestGuard:
    """Shared abort flag so ESC can stop a tune / SWR test from the UI thread."""

    def __init__(self) -> None:
        self.abort = threading.Event()
        self.active = False


def run_swr_test(drv, power_w: int = 10, seconds: float = 3.0, trip_swr: float = 3.0,
                 guard: TxTestGuard | None = None, on_sample: Callable[[float], None] | None = None,
                 interval: float = 0.15) -> SwrResult:
    guard = guard or TxTestGuard()
    guard.abort.clear()
    guard.active = True
    res = SwrResult(power_w=int(power_w), freq_hz=drv.state.freq_a if drv.state.vfo == "A" else drv.state.freq_b)
    saved = None
    keyed = False
    try:
        saved = drv.save_tx_state()
        drv.prepare_carrier(int(power_w))
        if guard.abort.is_set():
            res.aborted = True
            return res
        drv.set_ptt(True)
        keyed = True
        end = time.monotonic() + max(0.5, min(10.0, seconds))
        while time.monotonic() < end:
            if guard.abort.wait(interval):
                res.aborted = True
                break
            swr = drv.read_swr()
            res.samples.append(swr)
            if on_sample:
                on_sample(swr)
            if swr > trip_swr and len(res.samples) >= 2:   # 2 readings so one meter spike can't trip it
                res.tripped = True
                break
    except Exception as exc:  # noqa: BLE001 - reported to the UI, radio still restored below
        res.error = str(exc)
    finally:
        if keyed:
            for _ in range(3):        # make sure the radio really drops out of TX
                try:
                    drv.set_ptt(False)
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(0.1)
        if saved is not None:
            try:
                drv.restore_tx_state(saved)
            except Exception as exc:  # noqa: BLE001
                res.error = res.error or f"could not restore mode/power: {exc}"
        guard.active = False
    return res


def run_tune(drv, guard: TxTestGuard | None = None, timeout: float = 20.0,
             on_status: Callable[[str], None] | None = None) -> str:
    """Start the radio's internal antenna tuner and wait until it reports it has finished."""
    guard = guard or TxTestGuard()
    guard.abort.clear()
    guard.active = True
    try:
        drv.tuner_start()
        if on_status:
            on_status("Tuning...")
        time.sleep(0.4)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if guard.abort.wait(0.3):
                drv.tuner_stop()
                return "Tuning aborted."
            st = drv.tuner_status()
            if st is None:            # radio can't report tuning state - assume done after a short wait
                time.sleep(3.0)
                return "Tune command sent - check the radio's tuner indicator."
            if st != "tuning":
                return "Tuner tuned and ON." if st == "on" else "Tuner finished (tuner is OFF - check for high SWR)."
        drv.tuner_stop()
        return "Tuning timed out - check the antenna."
    finally:
        guard.active = False
