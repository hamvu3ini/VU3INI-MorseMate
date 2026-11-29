"""Native Icom CI-V driver for IC-7300 / IC-7300MK2 (pyserial, no Hamlib needed).

Frame: FE FE <to> <from> <cmd> [sub] [data...] FD ; controller address E0.
"""
from __future__ import annotations

import time

from ..morse import prosigns_to_rig
from .base import RigDriver, RigError, RigProfile

PREAMBLE = b"\xFE\xFE"
EOM = 0xFD
CONTROLLER = 0xE0
OK = 0xFB
NG = 0xFA

CMD_READ_FREQ = 0x03
CMD_READ_MODE = 0x04
CMD_SET_FREQ = 0x05
CMD_SET_MODE = 0x06
CMD_VFO = 0x07
CMD_LEVEL = 0x14
CMD_FUNC = 0x16
CMD_SEND_CW = 0x17
SUB_KEY_SPEED = 0x0C
SUB_CW_PITCH = 0x09
SUB_BREAK_IN = 0x47
CW_STOP = 0xFF
CMD_METER = 0x15
SUB_SWR = 0x12
SUB_RF_POWER = 0x0A
CMD_TX_TUNER = 0x1C
SUB_TX = 0x00
SUB_TUNER = 0x01
MODE_RTTY = 0x04
MAX_POWER_W = 100

MODES = {"CW": 0x03, "CW-R": 0x07}
MODE_NAMES = {v: k for k, v in MODES.items()}
BREAK_IN = {"Off": 0x00, "Semi": 0x01, "Full": 0x02}
BREAK_IN_NAMES = {v: k for k, v in BREAK_IN.items()}
ICOM_CW_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?.-,:'()=+\"@ ^")


def to_bcd_le(value: int, nbytes: int) -> bytes:
    """Little-endian packed BCD (frequency format)."""
    out = bytearray()
    for _ in range(nbytes):
        lo = value % 10
        value //= 10
        hi = value % 10
        value //= 10
        out.append((hi << 4) | lo)
    return bytes(out)


def from_bcd_le(data: bytes) -> int:
    value = 0
    for b in reversed(data):
        value = value * 100 + ((b >> 4) & 0xF) * 10 + (b & 0xF)
    return value


def to_bcd_be(value: int, nbytes: int) -> bytes:
    """Big-endian packed BCD (level format, e.g. 0255 -> 02 55)."""
    return bytes(reversed(to_bcd_le(value, nbytes)))


def from_bcd_be(data: bytes) -> int:
    return from_bcd_le(bytes(reversed(data)))


def frame(rig_addr: int, cmd: int, payload: bytes = b"", sub: int | None = None,
          controller: int = CONTROLLER) -> bytes:
    body = bytes([rig_addr, controller, cmd]) + (bytes([sub]) if sub is not None else b"") + payload
    return PREAMBLE + body + bytes([EOM])


def parse_frames(buf: bytearray) -> list[bytes]:
    """Extract complete frames (without preamble/EOM) from ``buf`` (consumed in place)."""
    frames = []
    while True:
        start = buf.find(PREAMBLE)
        if start < 0:
            buf.clear()
            return frames
        if start:
            del buf[:start]
        # collapse repeated FE
        i = 2
        while i < len(buf) and buf[i] == 0xFE:
            i += 1
        end = buf.find(bytes([EOM]), i)
        if end < 0:
            return frames
        frames.append(bytes(buf[i:end]))
        del buf[:end + 1]


def wpm_to_level(wpm: int) -> int:
    wpm = max(6, min(48, int(wpm)))
    return round((wpm - 6) * 255 / 42)


def level_to_wpm(level: int) -> int:
    return round(6 + level * 42 / 255)


def pitch_to_level(hz: int) -> int:
    hz = max(300, min(900, int(hz)))
    return round((hz - 300) * 255 / 600)


def level_to_pitch(level: int) -> int:
    return int(round((300 + level * 600 / 255) / 5.0) * 5)    # radio shows 5 Hz steps


def cw_payload(text: str) -> bytes:
    text = prosigns_to_rig(text.upper(), icom=True)
    return "".join(c for c in text if c in ICOM_CW_CHARS).encode("ascii")


class IcomDriver(RigDriver):
    def __init__(self, profile: RigProfile, transport, civ_address: int | None = None,
                 timeout: float = 0.5) -> None:
        super().__init__(profile)
        self.t = transport
        self.addr = civ_address if civ_address is not None else profile.civ_address
        self.timeout = timeout
        self._rx = bytearray()

    # -- low level
    def _transact(self, cmd: int, payload: bytes = b"", sub: int | None = None,
                  expect_data: bool = False) -> bytes:
        msg = frame(self.addr, cmd, payload, sub)
        with self.lock:
            self.t.reset_input_buffer()
            self._rx.clear()
            self.t.write(msg)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                chunk = self.t.read(64)
                if chunk:
                    self._rx.extend(chunk)
                for f in parse_frames(self._rx):
                    if len(f) < 3:
                        continue
                    to, frm, c = f[0], f[1], f[2]
                    if to == self.addr and frm == CONTROLLER:
                        continue  # USB echo-back of our own command
                    if to not in (CONTROLLER, 0x00) or frm != self.addr:
                        continue
                    if c == NG:
                        raise RigError(f"Radio rejected CI-V command 0x{cmd:02X}")
                    if c == OK and not expect_data:
                        return b""
                    if c == cmd:
                        return f[3:]
                if not chunk:
                    time.sleep(0.005)
        raise RigError(f"No CI-V reply to 0x{cmd:02X} (check address 0x{self.addr:02X}, baud, CI-V USB port)")

    # -- lifecycle
    def connect(self) -> None:
        self.poll()
        self.state.connected = True
        self.start_sender()

    def disconnect(self) -> None:
        super().disconnect()
        try:
            self.t.close()
        except Exception:  # noqa: BLE001
            pass

    # -- reads
    def read_freq(self) -> int:
        data = self._transact(CMD_READ_FREQ, expect_data=True)
        return from_bcd_le(data[:5])

    def read_mode(self) -> tuple[str, int]:
        data = self._transact(CMD_READ_MODE, expect_data=True)
        return MODE_NAMES.get(data[0], f"0x{data[0]:02X}"), (data[1] if len(data) > 1 else 1)

    def read_level(self, sub: int) -> int:
        data = self._transact(CMD_LEVEL, sub=sub, expect_data=True)
        return from_bcd_be(data[1:3])

    def read_break_in(self) -> str:
        data = self._transact(CMD_FUNC, sub=SUB_BREAK_IN, expect_data=True)
        return BREAK_IN_NAMES.get(data[1], "Semi")

    def poll(self):
        st = self.state
        f = self.read_freq()
        if st.vfo == "A":
            st.freq_a = f
        else:
            st.freq_b = f
        try:
            st.mode, st.filter = self.read_mode()
            st.wpm = level_to_wpm(self.read_level(SUB_KEY_SPEED))
            st.pitch = level_to_pitch(self.read_level(SUB_CW_PITCH))
            st.break_in = self.read_break_in()
        except RigError:
            pass
        st.transmitting = bool(self.sender and self.sender.busy)
        return st

    # -- writes
    def set_freq(self, hz: int, vfo: str = "A") -> None:
        if vfo != self.state.vfo:
            self.select_vfo(vfo)
            self._transact(CMD_SET_FREQ, to_bcd_le(int(hz), 5))
            self.select_vfo("B" if vfo == "A" else "A")
        else:
            self._transact(CMD_SET_FREQ, to_bcd_le(int(hz), 5))
        if vfo == "A":
            self.state.freq_a = int(hz)
        else:
            self.state.freq_b = int(hz)

    def select_vfo(self, vfo: str) -> None:
        self._transact(CMD_VFO, bytes([0x00 if vfo == "A" else 0x01]))
        self.state.vfo = vfo

    def set_mode(self, mode: str, filt: int | None = None) -> None:
        filt = filt or self.state.filter or 1
        if mode not in MODES:
            raise RigError(f"Unsupported mode {mode}")
        self._transact(CMD_SET_MODE, bytes([MODES[mode], max(1, min(3, filt))]))
        self.state.mode, self.state.filter = mode, filt

    def set_wpm(self, wpm: int) -> None:
        self._transact(CMD_LEVEL, to_bcd_be(wpm_to_level(wpm), 2), sub=SUB_KEY_SPEED)
        self.state.wpm = max(6, min(48, int(wpm)))

    def set_pitch(self, hz: int) -> None:
        self._transact(CMD_LEVEL, to_bcd_be(pitch_to_level(hz), 2), sub=SUB_CW_PITCH)
        self.state.pitch = int(hz)

    def set_break_in(self, mode: str) -> None:
        self._transact(CMD_FUNC, bytes([BREAK_IN[mode]]), sub=SUB_BREAK_IN)
        self.state.break_in = mode

    # -- CW
    def send_cw_chunk(self, text: str) -> None:
        payload = cw_payload(text)
        for i in range(0, len(payload), 30):
            self._transact(CMD_SEND_CW, payload[i:i + 30])

    # -- tuner / SWR test
    def set_ptt(self, on: bool) -> None:
        self._transact(CMD_TX_TUNER, bytes([0x01 if on else 0x00]), sub=SUB_TX)
        self.state.transmitting = on

    def read_swr(self) -> float:
        from .swr import ICOM_SWR_CAL, raw_to_swr
        data = self._transact(CMD_METER, sub=SUB_SWR, expect_data=True)
        return raw_to_swr(from_bcd_be(data[1:3]), ICOM_SWR_CAL)

    def save_tx_state(self) -> dict:
        data = self._transact(CMD_READ_MODE, expect_data=True)
        return {"mode": data[0], "filter": data[1] if len(data) > 1 else 1,
                "power": self.read_level(SUB_RF_POWER)}

    def prepare_carrier(self, power_w: int) -> None:
        level = round(max(1, min(MAX_POWER_W, power_w)) * 255 / MAX_POWER_W)
        self._transact(CMD_LEVEL, to_bcd_be(level, 2), sub=SUB_RF_POWER)
        self._transact(CMD_SET_MODE, bytes([MODE_RTTY, 1]))

    def restore_tx_state(self, saved: dict) -> None:
        self._transact(CMD_SET_MODE, bytes([saved["mode"], saved["filter"]]))
        self._transact(CMD_LEVEL, to_bcd_be(saved["power"], 2), sub=SUB_RF_POWER)

    def tuner_start(self) -> None:
        self._transact(CMD_TX_TUNER, bytes([0x02]), sub=SUB_TUNER)

    def tuner_stop(self) -> None:
        try:
            self._transact(CMD_TX_TUNER, bytes([0x01]), sub=SUB_TUNER)
        except RigError:
            pass

    def tuner_status(self) -> str | None:
        data = self._transact(CMD_TX_TUNER, sub=SUB_TUNER, expect_data=True)
        return {0x00: "off", 0x01: "on", 0x02: "tuning"}.get(data[1] if len(data) > 1 else -1)

    def stop_cw(self) -> None:
        try:
            self._transact(CMD_SEND_CW, bytes([CW_STOP]))
        except RigError:
            # fire-and-forget fallback so ESC always reaches the radio
            with self.lock:
                self.t.write(frame(self.addr, CMD_SEND_CW, bytes([CW_STOP])))
