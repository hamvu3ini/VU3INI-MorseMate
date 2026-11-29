"""Builds the right driver for the chosen profile / backend / keying method."""
from __future__ import annotations

from .base import RIG_PROFILES, RigDriver, RigError
from .hamlib import HamlibDriver
from .icom import IcomDriver
from .serialkey import LineKeyer, LineKeyerAdapter
from .yaesu import YaesuDriver


def open_serial(port: str, baud: int, stop_bits: int = 1, timeout: float = 0.05):
    try:
        import serial
    except ImportError as exc:  # pragma: no cover
        raise RigError("pyserial is not installed") from exc
    try:
        s = serial.Serial(port=port, baudrate=baud, bytesize=8, parity="N",
                          stopbits=serial.STOPBITS_TWO if stop_bits == 2 else serial.STOPBITS_ONE,
                          timeout=timeout, write_timeout=1.0, rtscts=False, dsrdtr=False)
        s.dtr = False
        s.rts = False
        return s
    except (OSError, ValueError) as exc:
        raise RigError(f"Cannot open {port}: {exc}") from exc


class RigSession:
    """A connected driver plus an optional DTR/RTS line keyer."""

    def __init__(self, driver: RigDriver, line_keyer: LineKeyerAdapter | None = None, key_port=None) -> None:
        self.driver = driver
        self.line_keyer = line_keyer
        self.key_port = key_port

    @property
    def state(self):
        return self.driver.state

    def send_cw(self, text: str, on_progress=None, on_done=None) -> None:
        if self.line_keyer:
            self.line_keyer.send_cw(text, on_progress, on_done)
        else:
            self.driver.send_cw(text, on_progress, on_done)

    def abort_cw(self) -> None:
        if self.line_keyer:
            self.line_keyer.abort_cw()
        self.driver.abort_cw()

    def busy(self) -> bool:
        if self.line_keyer:
            return self.line_keyer.busy
        return bool(self.driver.sender and self.driver.sender.busy)

    def close(self) -> None:
        if self.line_keyer:
            self.line_keyer.close()
        try:
            self.driver.disconnect()
        finally:
            if self.key_port is not None:
                try:
                    self.key_port.close()
                except Exception:  # noqa: BLE001
                    pass


def create_rig(profile_key: str, backend: str, primary_port: str, baud: int, civ_address: int | None = None,
               keying: str = "Native CAT/CI-V Text", secondary_port: str = "", lead_ms: float = 0,
               tail_ms: float = 0, yaesu_widths: dict[int, int] | None = None,
               transport=None) -> RigSession:
    """backend: 'Native (pyserial)' or 'Hamlib rigctld'."""
    if profile_key not in RIG_PROFILES:
        raise RigError(f"Unknown transceiver {profile_key}")
    profile = RIG_PROFILES[profile_key]
    if backend.startswith("Hamlib"):
        driver: RigDriver = HamlibDriver(profile, primary_port, baud, civ_address)
    else:
        t = transport or open_serial(primary_port, baud, profile.stop_bits)
        if profile.family == "icom":
            driver = IcomDriver(profile, t, civ_address)
        else:
            driver = YaesuDriver(profile, t, filter_widths=yaesu_widths)
    driver.connect()
    line = None
    key_port = None
    if keying in ("DTR", "RTS"):
        if secondary_port and secondary_port != primary_port:
            key_port = open_serial(secondary_port, 9600)
            port_obj = key_port
        elif transport is None and not backend.startswith("Hamlib"):
            port_obj = driver.t  # same port (IC-7300 single USB port)
        else:
            raise RigError("DTR/RTS keying needs a secondary COM port")
        line = LineKeyerAdapter(LineKeyer(port_obj, keying, lead_ms, tail_ms), lambda: driver.state.wpm)
    return RigSession(driver, line, key_port)
