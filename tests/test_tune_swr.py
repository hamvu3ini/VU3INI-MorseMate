"""TUNE and TEST SWR: protocol framing, safety trip, abort and mode/power restore."""
import threading
import time

import pytest

from morsemate.rig import RIG_PROFILES
from morsemate.rig import icom, yaesu
from morsemate.rig.hamlib import HamlibDriver
from morsemate.rig.swr import (ICOM_SWR_CAL, YAESU_SWR_CAL, TxTestGuard, raw_to_swr, run_swr_test, run_tune)


# ------------------------------------------------------------------ calibration
def test_swr_calibration_tables():
    assert raw_to_swr(0, ICOM_SWR_CAL) == 1.0
    assert raw_to_swr(48, ICOM_SWR_CAL) == pytest.approx(1.5)
    assert raw_to_swr(80, ICOM_SWR_CAL) == pytest.approx(2.0)
    assert raw_to_swr(100, ICOM_SWR_CAL) == pytest.approx(2.5)
    assert raw_to_swr(52, YAESU_SWR_CAL) == pytest.approx(1.5)
    assert raw_to_swr(126, YAESU_SWR_CAL) == pytest.approx(3.0)
    assert raw_to_swr(999, YAESU_SWR_CAL) == 25.0


# ------------------------------------------------------------------ mock radios
class IcomRadio:
    """Minimal IC-7300 CI-V model: mode, RF power, PTT, SWR meter, tuner."""

    def __init__(self, addr=0x94, swr_raw=20, tune_polls=2):
        self.addr = addr
        self.mode, self.fil, self.power = 0x03, 2, 255
        self.ptt = False
        self.ptt_log = []
        self.swr_raw = swr_raw
        self.tuner = 0x01
        self.tune_polls = tune_polls

    def __call__(self, data: bytes) -> bytes:
        body = data[2:-1]
        to, cmd, rest = body[0], body[2], body[3:]
        if to != self.addr:
            return b""

        def reply(payload):
            return icom.PREAMBLE + bytes([0xE0, self.addr]) + payload + bytes([0xFD])
        ok = reply(bytes([0xFB]))
        if cmd == 0x03:
            return reply(bytes([0x03]) + icom.to_bcd_le(14_025_000, 5))
        if cmd == 0x14 and rest[0] in (0x0C, 0x09) and len(rest) == 1:
            return reply(bytes([0x14, rest[0]]) + icom.to_bcd_be(128, 2))
        if cmd == 0x16 and len(rest) == 1:
            return reply(bytes([0x16, rest[0], 0x01]))
        if cmd == 0x04:
            return reply(bytes([0x04, self.mode, self.fil]))
        if cmd == 0x06:
            self.mode, self.fil = rest[0], rest[1]
            return ok
        if cmd == 0x14 and rest[0] == 0x0A:
            if len(rest) == 1:
                return reply(bytes([0x14, 0x0A]) + icom.to_bcd_be(self.power, 2))
            self.power = icom.from_bcd_be(rest[1:3])
            return ok
        if cmd == 0x15 and rest[0] == 0x12:
            return reply(bytes([0x15, 0x12]) + icom.to_bcd_be(self.swr_raw if self.ptt else 0, 2))
        if cmd == 0x1C and rest[0] == 0x00:
            self.ptt = rest[1] == 0x01
            self.ptt_log.append(self.ptt)
            return ok
        if cmd == 0x1C and rest[0] == 0x01:
            if len(rest) == 1:
                if self.tuner == 0x02:
                    self.tune_polls -= 1
                    if self.tune_polls <= 0:
                        self.tuner = 0x01
                return reply(bytes([0x1C, 0x01, self.tuner]))
            self.tuner = rest[1]
            return ok
        return ok


class YaesuRadio:
    def __init__(self, swr_raw=26, tune_polls=2):
        self.md, self.pc = "3", 100
        self.ptt_log = []
        self.ptt = False
        self.swr_raw = swr_raw
        self.ac = "001"
        self.tune_polls = tune_polls
        self.cmds = []

    def __call__(self, data: bytes) -> bytes:
        cmd = data.decode().rstrip(";")
        self.cmds.append(cmd)
        if cmd == "MD0":
            return f"MD0{self.md};".encode()
        if cmd.startswith("MD0"):
            self.md = cmd[3]
        elif cmd == "PC":
            return f"PC{self.pc:03d};".encode()
        elif cmd.startswith("PC"):
            self.pc = int(cmd[2:])
        elif cmd in ("TX0", "TX1"):
            self.ptt = cmd == "TX1"
            self.ptt_log.append(self.ptt)
        elif cmd == "RM6":
            return f"RM6{self.swr_raw if self.ptt else 0:03d}000;".encode()
        elif cmd == "AC002":
            self.ac = "020"
        elif cmd == "AC":
            if self.ac == "020":
                self.tune_polls -= 1
                if self.tune_polls <= 0:
                    self.ac = "001"
            return f"AC{self.ac};".encode()
        return b""


def make(kind, mock_serial, **kw):
    if kind == "icom":
        radio = IcomRadio(**kw)
        drv = icom.IcomDriver(RIG_PROFILES["IC-7300"], mock_serial(radio))
    else:
        radio = YaesuRadio(**kw)
        drv = yaesu.YaesuDriver(RIG_PROFILES["FTDX10"], mock_serial(radio))
    drv.state.freq_a = 14_025_000
    return radio, drv


# ------------------------------------------------------------------ SWR test
@pytest.mark.parametrize("kind,raw,expected", [("icom", 24, 1.25), ("yaesu", 26, 1.2)])
def test_swr_test_reads_and_restores(mock_serial, kind, raw, expected):
    radio, drv = make(kind, mock_serial, swr_raw=raw)
    res = run_swr_test(drv, power_w=10, seconds=0.6, trip_swr=3.0, interval=0.05)
    assert not res.error and not res.tripped and not res.aborted
    assert res.samples and res.avg_swr == pytest.approx(expected, abs=0.01)
    assert radio.ptt_log[0] is True and radio.ptt_log[-1] is False and not radio.ptt
    if kind == "icom":
        assert (radio.mode, radio.fil, radio.power) == (0x03, 2, 255)   # CW, FIL2, full power restored
    else:
        assert (radio.md, radio.pc) == ("3", 100)
        assert "PC010" in radio.cmds and "MD06" in radio.cmds         # 10 W, RTTY carrier used
    assert "14.025 MHz" in res.summary() and "10 W" in res.summary()


def test_icom_test_power_and_mode_frames(mock_serial):
    radio, drv = make("icom", mock_serial)
    port = drv.t
    run_swr_test(drv, power_w=10, seconds=0.3, interval=0.05)
    assert icom.frame(0x94, 0x14, bytes([0x00, 0x26]), sub=0x0A) in port.written   # 10 W = level 26
    assert icom.frame(0x94, 0x06, bytes([0x04, 0x01])) in port.written             # RTTY
    assert icom.frame(0x94, 0x1C, bytes([0x01]), sub=0x00) in port.written         # TX on
    assert port.written.count(icom.frame(0x94, 0x1C, bytes([0x00]), sub=0x00)) >= 1  # TX off


@pytest.mark.parametrize("kind,raw", [("icom", 200), ("yaesu", 200)])
def test_high_swr_trips_and_unkeys(mock_serial, kind, raw):
    radio, drv = make(kind, mock_serial, swr_raw=raw)
    t0 = time.monotonic()
    res = run_swr_test(drv, power_w=10, seconds=5.0, trip_swr=3.0, interval=0.05)
    assert res.tripped and "STOPPED" in res.summary()
    assert time.monotonic() - t0 < 1.0
    assert radio.ptt is False


def test_abort_unkeys_quickly(mock_serial):
    radio, drv = make("yaesu", mock_serial)
    guard = TxTestGuard()
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("r", run_swr_test(drv, 10, 8.0, 3.0, guard, interval=0.05)))
    th.start()
    time.sleep(0.3)
    assert guard.active
    guard.abort.set()
    th.join(1.0)
    assert not th.is_alive() and out["r"].aborted and not radio.ptt and not guard.active
    assert (radio.md, radio.pc) == ("3", 100)


def test_error_mid_test_still_unkeys_and_restores(mock_serial):
    radio, drv = make("icom", mock_serial)
    calls = {"n": 0}
    orig = drv.read_swr

    def flaky():
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("serial glitch")
        return orig()
    drv.read_swr = flaky
    res = run_swr_test(drv, 10, 2.0, interval=0.05)
    assert "serial glitch" in res.error
    assert radio.ptt is False and radio.power == 255 and radio.mode == 0x03


# ------------------------------------------------------------------ TUNE
@pytest.mark.parametrize("kind", ["icom", "yaesu"])
def test_tune_waits_for_tuner(mock_serial, kind):
    radio, drv = make(kind, mock_serial, tune_polls=2)
    msg = run_tune(drv, timeout=5)
    assert "tuned and ON" in msg
    if kind == "icom":
        assert icom.frame(0x94, 0x1C, bytes([0x02]), sub=0x01) in drv.t.written
    else:
        assert "AC002" in radio.cmds


def test_tune_abort(mock_serial):
    radio, drv = make("icom", mock_serial, tune_polls=1000)
    guard = TxTestGuard()
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("m", run_tune(drv, guard, timeout=10)))
    th.start()
    time.sleep(0.6)
    guard.abort.set()
    th.join(2)
    assert out["m"] == "Tuning aborted."


# ------------------------------------------------------------------ Hamlib
def test_hamlib_swr_and_tune_commands():
    from test_rig_protocols import MockRigctld
    srv = MockRigctld()
    srv.state.update({"SWR": 1.4, "RFPOWER": 1.0})
    srv.start()
    drv = HamlibDriver(RIG_PROFILES["IC-7300"], spawn=False, tcp_port=srv.port)
    drv.connect()
    try:
        res = run_swr_test(drv, 10, 0.4, interval=0.05)
        assert res.avg_swr == pytest.approx(1.4)
        drv.tuner_start()
        time.sleep(0.05)
        for line in ("L RFPOWER 0.10", "M RTTY 0", "T 1", "T 0", "M CW 500", "L RFPOWER 1.00", "G TUNE"):
            assert line in srv.lines, line
    finally:
        drv.disconnect()
