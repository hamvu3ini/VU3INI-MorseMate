"""Hamlib ``rigctld`` (v4.7.2+) process manager and TCP client driver."""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

from ..paths import hamlib_dir
from .base import RigDriver, RigError, RigProfile

DEFAULT_PORT = 4532


def rigctld_path() -> Path | None:
    exe = "rigctld.exe" if os.name == "nt" else "rigctld"
    bundled = hamlib_dir() / exe
    if bundled.exists():
        return bundled
    found = shutil.which("rigctld")
    return Path(found) if found else None


def rigctl_path() -> Path | None:
    exe = "rigctl.exe" if os.name == "nt" else "rigctl"
    bundled = hamlib_dir() / exe
    if bundled.exists():
        return bundled
    found = shutil.which("rigctl")
    return Path(found) if found else None


def resolve_model_number(profile: RigProfile) -> int:
    """Look the model up in ``rigctl -l`` (falls back to the built-in table)."""
    exe = rigctl_path()
    if not exe:
        return profile.hamlib_model
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        out = subprocess.run([str(exe), "-l"], capture_output=True, text=True, timeout=8,
                             creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return profile.hamlib_model
    want = profile.name.split(" ", 1)[1].replace("-", "").upper()
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+\S+\s+(\S+)", line)
        if m and m.group(2).replace("-", "").upper() == want:
            return int(m.group(1))
    return profile.hamlib_model


class RigctldProcess:
    def __init__(self, profile: RigProfile, port_name: str, baud: int, civ_address: int | None = None,
                 tcp_port: int = DEFAULT_PORT) -> None:
        self.profile = profile
        self.port_name = port_name
        self.baud = baud
        self.civ = civ_address
        self.tcp_port = tcp_port
        self.proc: subprocess.Popen | None = None

    def command_line(self, exe: str, model: int) -> list[str]:
        cmd = [exe, "-m", str(model), "-r", self.port_name, "-s", str(self.baud), "-t", str(self.tcp_port),
               "-T", "127.0.0.1"]
        if self.profile.family == "icom" and self.civ is not None:
            cmd += ["-c", f"0x{self.civ:02X}"]
        if self.profile.stop_bits == 2:
            cmd += ["--set-conf=stop_bits=2"]
        return cmd

    def start(self, timeout: float = 8.0) -> None:
        exe = rigctld_path()
        if exe is None:
            raise RigError("rigctld not found - reinstall MorseMate or use the native driver")
        cmd = self.command_line(str(exe), resolve_model_number(self.profile))
        flags = 0x08000000 if os.name == "nt" else 0
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                     creationflags=flags, cwd=str(exe.parent))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                err = (self.proc.stderr.read() or b"").decode(errors="replace") if self.proc.stderr else ""
                raise RigError(f"rigctld exited: {err.strip()[:300]}")
            try:
                with socket.create_connection(("127.0.0.1", self.tcp_port), timeout=0.3):
                    return
            except OSError:
                time.sleep(0.2)
        self.stop()
        raise RigError("rigctld did not start listening")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


class RigctldClient:
    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT, timeout: float = 2.0) -> None:
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = b""

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _readline(self) -> str:
        while b"\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RigError("rigctld closed the connection")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode(errors="replace").strip()

    def cmd(self, line: str, reply_lines: int = 0) -> list[str]:
        """Send a command. ``reply_lines`` = number of value lines for get commands;
        set commands return 'RPRT n' which is checked."""
        self.sock.sendall((line + "\n").encode())
        if reply_lines == 0:
            r = self._readline()
            if r.startswith("RPRT"):
                code = int(r.split()[1])
                if code != 0:
                    raise RigError(f"rigctld '{line}' failed (RPRT {code})")
                return []
            return [r]
        out = []
        for _ in range(reply_lines):
            r = self._readline()
            if r.startswith("RPRT") and int(r.split()[1]) != 0:
                raise RigError(f"rigctld '{line}' failed ({r})")
            out.append(r)
        return out


class HamlibDriver(RigDriver):
    def __init__(self, profile: RigProfile, port_name: str = "", baud: int = 0, civ_address: int | None = None,
                 tcp_port: int = DEFAULT_PORT, spawn: bool = True, host: str = "127.0.0.1") -> None:
        super().__init__(profile)
        self.proc = RigctldProcess(profile, port_name, baud or profile.default_baud, civ_address, tcp_port) \
            if spawn else None
        self.host = host
        self.tcp_port = tcp_port
        self.client: RigctldClient | None = None

    def connect(self) -> None:
        if self.proc:
            self.proc.start()
        self.client = RigctldClient(self.host, self.tcp_port)
        self.poll()
        self.state.connected = True
        self.start_sender()

    def disconnect(self) -> None:
        super().disconnect()
        if self.client:
            self.client.close()
        if self.proc:
            self.proc.stop()

    def _c(self) -> RigctldClient:
        if not self.client:
            raise RigError("Not connected")
        return self.client

    def poll(self):
        c = self._c()
        st = self.state
        with self.lock:
            f = int(float(c.cmd("f", 1)[0]))
            if st.vfo == "A":
                st.freq_a = f
            else:
                st.freq_b = f
            try:
                mode, _pb = c.cmd("m", 2)
                st.mode = "CW-R" if mode == "CWR" else ("CW" if mode == "CW" else mode)
                st.wpm = int(float(c.cmd("l KEYSPD", 1)[0]))
                st.pitch = int(float(c.cmd("l CWPITCH", 1)[0]))
            except (RigError, ValueError):
                pass
        st.transmitting = bool(self.sender and self.sender.busy)
        return st

    def set_freq(self, hz: int, vfo: str = "A") -> None:
        with self.lock:
            if vfo == self.state.vfo:
                self._c().cmd(f"F {int(hz)}")
            else:   # rigctld: set_freq with an explicit VFO argument is not portable; switch, set, restore
                self._c().cmd(f"V VFO{vfo}")
                self._c().cmd(f"F {int(hz)}")
                self._c().cmd(f"V VFO{self.state.vfo}")
        if vfo == "A":
            self.state.freq_a = int(hz)
        else:
            self.state.freq_b = int(hz)

    def select_vfo(self, vfo: str) -> None:
        with self.lock:
            self._c().cmd(f"V VFO{vfo}")
        self.state.vfo = vfo

    def set_mode(self, mode: str, filt: int | None = None) -> None:
        widths = {1: 1200, 2: 500, 3: 250}
        filt = filt or self.state.filter or 2
        with self.lock:
            self._c().cmd(f"M {'CWR' if mode == 'CW-R' else 'CW'} {widths.get(filt, 500)}")
        self.state.mode, self.state.filter = mode, filt

    def set_wpm(self, wpm: int) -> None:
        with self.lock:
            self._c().cmd(f"L KEYSPD {int(wpm)}")
        self.state.wpm = int(wpm)

    def set_pitch(self, hz: int) -> None:
        with self.lock:
            self._c().cmd(f"L CWPITCH {int(hz)}")
        self.state.pitch = int(hz)

    def set_break_in(self, mode: str) -> None:
        with self.lock:
            self._c().cmd(f"U FBKIN {1 if mode == 'Full' else 0}")
            self._c().cmd(f"U SBKIN {1 if mode == 'Semi' else 0}")
        self.state.break_in = mode

    # -- tuner / SWR test
    def set_ptt(self, on: bool) -> None:
        with self.lock:
            self._c().cmd(f"T {1 if on else 0}")
        self.state.transmitting = on

    def read_swr(self) -> float:
        with self.lock:
            return float(self._c().cmd("l SWR", 1)[0])

    def save_tx_state(self) -> dict:
        with self.lock:
            mode, pb = self._c().cmd("m", 2)
            power = float(self._c().cmd("l RFPOWER", 1)[0])
        return {"mode": mode, "passband": pb, "power": power}

    def prepare_carrier(self, power_w: int) -> None:
        with self.lock:
            self._c().cmd(f"L RFPOWER {max(0.05, min(1.0, power_w / 100.0)):.2f}")
            self._c().cmd("M RTTY 0")

    def restore_tx_state(self, saved: dict) -> None:
        with self.lock:
            self._c().cmd(f"M {saved['mode']} {saved['passband']}")
            self._c().cmd(f"L RFPOWER {saved['power']:.2f}")

    def tuner_start(self) -> None:
        with self.lock:
            self._c().cmd("G TUNE")

    def send_cw_chunk(self, text: str) -> None:
        with self.lock:
            self._c().cmd(f"b {text.upper()}")

    def stop_cw(self) -> None:
        with self.lock:
            self._c().cmd("\\stop_morse")
