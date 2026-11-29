"""Native Yaesu CAT driver for FTDX10 / FT-710 (ASCII ';' terminated commands).

CW text is sent the way Hamlib's newcat backend does it: the text is written
into message memory with ``KM1<text>;`` and played with ``KY6;`` (the radio's
keyer generates the timing). Speed: ``KSnnn;`` (4-60), pitch ``KPnn;``
(300-1050 Hz, 10 Hz steps), break-in ``BIn;``, mode ``MD0n;`` (3 = CW-U, 7 = CW-L),
width ``SH00nn;``, VFO ``FA/FB`` with 9 digits.
"""
from __future__ import annotations

import time

from ..morse import prosigns_to_rig
from .base import RigDriver, RigError, RigProfile

MODES = {"CW": "3", "CW-R": "7"}
MODE_NAMES = {"3": "CW", "7": "CW-R"}
# Default SH width index per FIL slot (FTDX10 CAT table 3, CW: 13=1200, 10=500, 5=250 Hz)
DEFAULT_FILTER_WIDTH_INDEX = {1: 13, 2: 10, 3: 5}
WIDTH_HZ = {1: 50, 2: 100, 3: 150, 4: 200, 5: 250, 6: 300, 7: 350, 8: 400, 9: 450, 10: 500, 11: 600,
            12: 800, 13: 1200, 14: 1400, 15: 1700, 16: 2000, 17: 2400, 18: 3000}
YAESU_CW_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?.,=-+@ ")


def cmd_freq(vfo: str, hz: int) -> str:
    return f"F{'A' if vfo == 'A' else 'B'}{int(hz):09d};"


def cmd_mode(mode: str) -> str:
    if mode not in MODES:
        raise RigError(f"Unsupported mode {mode}")
    return f"MD0{MODES[mode]};"


def cmd_key_speed(wpm: int) -> str:
    return f"KS{max(4, min(60, int(wpm))):03d};"


def cmd_pitch(hz: int) -> str:
    step = round((max(300, min(1050, int(hz))) - 300) / 10)
    return f"KP{step:02d};"


def cmd_break_in(mode: str) -> str:
    return f"BI{0 if mode == 'Off' else 1};"


def cmd_width(index: int) -> str:
    return f"SH00{max(0, min(23, int(index))):02d};"


def cmd_keyer_memory(text: str, channel: int = 1) -> str:
    text = prosigns_to_rig(text.upper(), icom=False)
    text = "".join(c for c in text if c in YAESU_CW_CHARS)[:50]
    return f"KM{channel}{text};"


def cmd_play_message(channel: int = 1) -> str:
    # Message keyer channels play back as 6..A (Hamlib newcat convention)
    return f"KY{'6789A'[channel - 1]};"


class YaesuDriver(RigDriver):
    def __init__(self, profile: RigProfile, transport, timeout: float = 0.5,
                 filter_widths: dict[int, int] | None = None) -> None:
        super().__init__(profile)
        self.t = transport
        self.timeout = timeout
        self.filter_widths = dict(DEFAULT_FILTER_WIDTH_INDEX)
        if filter_widths:
            self.filter_widths.update(filter_widths)

    # -- low level
    def _write(self, cmd: str) -> None:
        with self.lock:
            self.t.write(cmd.encode("ascii"))

    def _query(self, cmd: str) -> str:
        """Send a read command (e.g. 'FA;') and return the reply without the terminator."""
        prefix = cmd.rstrip(";")[:2]
        with self.lock:
            self.t.reset_input_buffer()
            self.t.write(cmd.encode("ascii"))
            buf = b""
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                chunk = self.t.read(64)
                if chunk:
                    buf += chunk
                    while b";" in buf:
                        line, buf = buf.split(b";", 1)
                        s = line.decode("ascii", "replace").strip()
                        if s == "?":
                            raise RigError(f"Radio rejected CAT command {cmd}")
                        if s.startswith(prefix):
                            return s
                else:
                    time.sleep(0.005)
        raise RigError(f"No CAT reply to {cmd} (check CAT RATE, Enhanced COM port, stop bits)")

    # -- lifecycle
    def connect(self) -> None:
        self.state.radio_id = self._query("ID;")[2:]
        self.poll()
        self.state.connected = True
        self.start_sender()

    def disconnect(self) -> None:
        super().disconnect()
        try:
            self.t.close()
        except Exception:  # noqa: BLE001
            pass

    def poll(self):
        st = self.state
        st.freq_a = int(self._query("FA;")[2:])
        try:
            st.freq_b = int(self._query("FB;")[2:])
            md = self._query("MD0;")
            st.mode = MODE_NAMES.get(md[-1], st.mode)
            st.wpm = int(self._query("KS;")[2:])
            st.pitch = 300 + 10 * int(self._query("KP;")[2:])
            st.break_in = "Off" if self._query("BI;")[2:] == "0" else (st.break_in if st.break_in != "Off" else "Semi")
        except (RigError, ValueError):
            pass
        st.transmitting = bool(self.sender and self.sender.busy)
        return st

    # -- writes
    def set_freq(self, hz: int, vfo: str = "A") -> None:
        self._write(cmd_freq(vfo, hz))
        if vfo == "A":
            self.state.freq_a = int(hz)
        else:
            self.state.freq_b = int(hz)

    def select_vfo(self, vfo: str) -> None:
        # FT0; / FT1; select the transmit VFO; MorseMate tracks the operating VFO locally
        self._write(f"FT{0 if vfo == 'A' else 1};")
        self.state.vfo = vfo

    def set_mode(self, mode: str, filt: int | None = None) -> None:
        self._write(cmd_mode(mode))
        self.state.mode = mode
        if filt:
            self.set_filter(filt)

    def set_filter(self, filt: int) -> None:
        self._write(cmd_width(self.filter_widths.get(filt, 10)))
        self.state.filter = filt

    def set_wpm(self, wpm: int) -> None:
        self._write(cmd_key_speed(wpm))
        self.state.wpm = max(4, min(60, int(wpm)))

    def set_pitch(self, hz: int) -> None:
        self._write(cmd_pitch(hz))
        self.state.pitch = int(hz)

    def set_break_in(self, mode: str) -> None:
        # Yaesu CAT exposes break-in on/off; semi vs full is chosen in the radio menu (CW BK-IN TYPE)
        self._write(cmd_break_in(mode))
        self.state.break_in = mode

    # -- CW
    def send_cw_chunk(self, text: str) -> None:
        self._write(cmd_keyer_memory(text, 1))
        self._write(cmd_play_message(1))

    # -- tuner / SWR test
    def set_ptt(self, on: bool) -> None:
        self._write("TX1;" if on else "TX0;")
        self.state.transmitting = on

    def read_swr(self) -> float:
        from .swr import YAESU_SWR_CAL, raw_to_swr
        reply = self._query("RM6;")            # RM6 + 3-digit value (0-255) + 000
        return raw_to_swr(int(reply[3:6]), YAESU_SWR_CAL)

    def save_tx_state(self) -> dict:
        return {"mode": self._query("MD0;")[-1], "power": int(self._query("PC;")[2:5])}

    def prepare_carrier(self, power_w: int) -> None:
        self._write(f"PC{max(5, min(100, int(power_w))):03d};")
        self._write("MD06;")                   # RTTY-LSB: keyed RTTY = steady mark carrier
        time.sleep(0.15)

    def restore_tx_state(self, saved: dict) -> None:
        self._write(f"MD0{saved['mode']};")
        self._write(f"PC{saved['power']:03d};")

    def tuner_start(self) -> None:
        self._write("AC002;")

    def tuner_stop(self) -> None:
        self._write("AC002;")                  # P2=2 toggles tuning start / stop

    def tuner_status(self) -> str | None:
        reply = self._query("AC;")             # AC P1 P2 P3
        if len(reply) < 5:
            return None
        p2, p3 = reply[3], reply[4]
        if p2 == "2":
            return "tuning"
        return "on" if p2 == "1" or p3 == "1" else "off"

    def stop_cw(self) -> None:
        # Yaesu CAT has no documented "stop keyer" command: drop TX immediately.
        self._write("TX0;")
