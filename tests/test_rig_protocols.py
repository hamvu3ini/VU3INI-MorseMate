"""Rig protocol tests with mock serial ports and a mock rigctld TCP server."""
import socket
import threading
import time

import pytest

from morsemate.rig import RIG_PROFILES, RigError
from morsemate.rig import icom, yaesu
from morsemate.rig.base import CwSender
from morsemate.rig.factory import create_rig
from morsemate.rig.hamlib import HamlibDriver, RigctldProcess, resolve_model_number
from morsemate.rig.serialkey import LineKeyer


# ------------------------------------------------------------------ Icom CI-V
def test_civ_send_cw_frame_ic7300():
    assert icom.frame(0x94, 0x17, b"CQ") == bytes([0xFE, 0xFE, 0x94, 0xE0, 0x17, 0x43, 0x51, 0xFD])


def test_civ_abort_frame_ic7300mk2():
    assert RIG_PROFILES["IC-7300MK2"].civ_address == 0xB6
    assert icom.frame(0xB6, 0x17, bytes([0xFF])) == bytes([0xFE, 0xFE, 0xB6, 0xE0, 0x17, 0xFF, 0xFD])


def test_civ_bcd_frequency_and_levels():
    assert icom.to_bcd_le(14_025_000, 5) == bytes([0x00, 0x50, 0x02, 0x14, 0x00])
    assert icom.from_bcd_le(bytes([0x00, 0x50, 0x02, 0x14, 0x00])) == 14_025_000
    assert icom.to_bcd_be(255, 2) == bytes([0x02, 0x55])
    assert icom.wpm_to_level(6) == 0 and icom.wpm_to_level(48) == 255
    assert icom.level_to_wpm(icom.wpm_to_level(25)) == 25
    assert icom.level_to_pitch(icom.pitch_to_level(600)) == 600


def test_civ_payload_sanitises_text():
    assert icom.cw_payload("cq de vu3ini <ar>~") == b"CQ DE VU3INI +"


def test_civ_frame_parser_handles_echo_and_noise():
    buf = bytearray(b"\x00\x11" + icom.frame(0x94, 0x03) + bytes([0xFE, 0xFE, 0xE0, 0x94, 0xFB, 0xFD]))
    frames = icom.parse_frames(buf)
    assert frames[0][:3] == bytes([0x94, 0xE0, 0x03])     # echo
    assert frames[1] == bytes([0xE0, 0x94, 0xFB])          # OK


def icom_radio(addr=0x94, echo=True, state=None):
    st = state if state is not None else {"freq": 7_025_000, "mode": 0x03, "fil": 2, "spd": 100, "pitch": 128, "bk": 1}

    def respond(data: bytes) -> bytes:
        body = data[2:-1]
        to, cmd = body[0], body[2]
        out = data if echo else b""
        if to != addr:
            return out
        def reply(payload):
            return icom.PREAMBLE + bytes([0xE0, addr]) + payload + bytes([0xFD])
        if cmd == 0x03:
            return out + reply(bytes([0x03]) + icom.to_bcd_le(st["freq"], 5))
        if cmd == 0x04:
            return out + reply(bytes([0x04, st["mode"], st["fil"]]))
        if cmd == 0x14 and len(body) == 4:
            key = "spd" if body[3] == 0x0C else "pitch"
            return out + reply(bytes([0x14, body[3]]) + icom.to_bcd_be(st[key], 2))
        if cmd == 0x16 and len(body) == 4:
            return out + reply(bytes([0x16, 0x47, st["bk"]]))
        if cmd == 0x05:
            st["freq"] = icom.from_bcd_le(body[3:8])
        if cmd == 0x14 and len(body) > 4 and body[3] == 0x0C:
            st["spd"] = icom.from_bcd_be(body[4:6])
        return out + reply(bytes([0xFB]))
    return respond, st


@pytest.mark.parametrize("profile,addr", [("IC-7300", 0x94), ("IC-7300MK2", 0xB6)])
def test_icom_driver_connect_poll_and_control(mock_serial, profile, addr):
    responder, st = icom_radio(addr)
    port = mock_serial(responder)
    drv = icom.IcomDriver(RIG_PROFILES[profile], port)
    drv.connect()
    try:
        assert drv.state.freq_a == 7_025_000
        assert drv.state.mode == "CW" and drv.state.filter == 2
        assert drv.state.break_in == "Semi"
        drv.set_freq(14_030_500)
        assert st["freq"] == 14_030_500
        drv.set_wpm(30)
        assert icom.level_to_wpm(st["spd"]) == 30
        drv.set_mode("CW-R", 3)
        assert port.written[-1] == icom.frame(addr, 0x06, bytes([0x07, 0x03]))
        drv.send_cw_chunk("CQ TEST")
        assert port.written[-1] == icom.frame(addr, 0x17, b"CQ TEST")
        drv.stop_cw()
        assert port.written[-1] == icom.frame(addr, 0x17, bytes([0xFF]))
    finally:
        drv.disconnect()


def test_icom_ng_and_timeout(mock_serial):
    def ng(data):
        return icom.PREAMBLE + bytes([0xE0, 0x94, 0xFA, 0xFD])
    drv = icom.IcomDriver(RIG_PROFILES["IC-7300"], mock_serial(ng), timeout=0.1)
    with pytest.raises(RigError, match="rejected"):
        drv.set_wpm(20)
    drv2 = icom.IcomDriver(RIG_PROFILES["IC-7300"], mock_serial(), timeout=0.1)
    with pytest.raises(RigError, match="No CI-V reply"):
        drv2.read_freq()


def test_icom_long_text_is_split_into_30_char_frames(mock_serial):
    responder, _ = icom_radio()
    port = mock_serial(responder)
    drv = icom.IcomDriver(RIG_PROFILES["IC-7300"], port)
    drv.send_cw_chunk("A" * 45)
    cw_frames = [w for w in port.written if w[4] == 0x17]
    assert [len(f) - 6 for f in cw_frames] == [30, 15]


# ------------------------------------------------------------------ Yaesu CAT
def test_yaesu_command_formatting():
    assert yaesu.cmd_key_speed(20) == "KS020;"
    assert yaesu.cmd_key_speed(99) == "KS060;"
    assert yaesu.cmd_pitch(600) == "KP30;"
    assert yaesu.cmd_pitch(300) == "KP00;" and yaesu.cmd_pitch(1050) == "KP75;"
    assert yaesu.cmd_mode("CW") == "MD03;" and yaesu.cmd_mode("CW-R") == "MD07;"
    assert yaesu.cmd_freq("A", 14_025_000) == "FA014025000;"
    assert yaesu.cmd_freq("B", 7_030_000) == "FB007030000;"
    assert yaesu.cmd_break_in("Off") == "BI0;" and yaesu.cmd_break_in("Full") == "BI1;"
    assert yaesu.cmd_width(5) == "SH0005;"
    assert yaesu.cmd_keyer_memory("cq de vu3ini <ar>") == "KM1CQ DE VU3INI +;"
    assert yaesu.cmd_keyer_memory("X" * 80).count("X") == 50
    assert yaesu.cmd_play_message(1) == "KY6;"


def yaesu_radio(radio_id="0761"):
    st = {"FA": 14_025_000, "FB": 7_010_000, "MD": "3", "KS": 22, "KP": 30, "BI": "1"}

    def respond(data: bytes) -> bytes:
        cmd = data.decode().rstrip(";")
        if cmd == "ID":
            return f"ID{radio_id};".encode()
        if cmd in ("FA", "FB"):
            return f"{cmd}{st[cmd]:09d};".encode()
        if cmd == "MD0":
            return f"MD0{st['MD']};".encode()
        if cmd == "KS":
            return f"KS{st['KS']:03d};".encode()
        if cmd == "KP":
            return f"KP{st['KP']:02d};".encode()
        if cmd == "BI":
            return f"BI{st['BI']};".encode()
        if cmd == "ZZ":
            return b"?;"
        return b""
    return respond, st


@pytest.mark.parametrize("profile,rid", [("FTDX10", "0761"), ("FT-710", "0800")])
def test_yaesu_driver(mock_serial, profile, rid):
    responder, _ = yaesu_radio(rid)
    port = mock_serial(responder)
    drv = yaesu.YaesuDriver(RIG_PROFILES[profile], port)
    drv.connect()
    try:
        assert drv.state.radio_id == rid
        assert drv.state.freq_a == 14_025_000 and drv.state.freq_b == 7_010_000
        assert drv.state.wpm == 22 and drv.state.pitch == 600 and drv.state.mode == "CW"
        drv.set_wpm(28)
        assert port.written[-1] == b"KS028;"
        drv.set_filter(3)
        assert port.written[-1] == b"SH0005;"
        drv.send_cw_chunk("TEST")
        assert port.written[-2:] == [b"KM1TEST;", b"KY6;"]
        drv.stop_cw()
        assert port.written[-1] == b"TX0;"
    finally:
        drv.disconnect()
    assert port.closed


def test_yaesu_rejected_command(mock_serial):
    responder, _ = yaesu_radio()
    drv = yaesu.YaesuDriver(RIG_PROFILES["FTDX10"], mock_serial(responder), timeout=0.2)
    with pytest.raises(RigError, match="rejected"):
        drv._query("ZZ;")


def test_profiles_stop_bits_and_hamlib_models():
    assert RIG_PROFILES["FTDX10"].stop_bits == 2 and RIG_PROFILES["FT-710"].stop_bits == 1
    assert {k: p.hamlib_model for k, p in RIG_PROFILES.items()} == {
        "IC-7300": 3073, "IC-7300MK2": 3094, "FTDX10": 1042, "FT-710": 1049}


# ------------------------------------------------------------------ CW sender / abort
def test_cw_sender_chunks_progress_and_abort():
    sent, aborted = [], []
    s = CwSender(sent.append, lambda: aborted.append(True), lambda: 60, chunk_size=8)
    assert CwSender.split("CQ CQ DE VU3INI K", 8) == ["CQ CQ ", "DE ", "VU3INI ", "K"]
    progress, done = [], []
    s.enqueue(__import__("morsemate.rig.base", fromlist=["CwJob"]).CwJob(
        "CQ CQ DE VU3INI VU3INI VU3INI K", progress.append, done.append))
    time.sleep(0.4)
    s.abort()
    time.sleep(0.2)
    assert aborted == [True]
    assert done == [False]
    assert sent and len(sent) < 6
    assert progress and progress == sorted(progress)
    s.close()


def test_factory_native_with_mock_transport(mock_serial):
    responder, _ = icom_radio()
    sess = create_rig("IC-7300", "Native (pyserial)", "COM9", 115200, 0x94, transport=mock_serial(responder))
    assert sess.state.connected and sess.state.freq_a == 7_025_000
    sess.close()


# ------------------------------------------------------------------ Hamlib rigctld
class MockRigctld(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.lines: list[str] = []
        self.state = {"freq": 14025000, "KEYSPD": 24, "CWPITCH": 600}

    def run(self):
        conn, _ = self.srv.accept()
        f = conn.makefile("rwb", buffering=0)
        while True:
            raw = f.readline()
            if not raw:
                break
            line = raw.decode().strip()
            self.lines.append(line)
            if line == "f":
                f.write(f"{self.state['freq']}\n".encode())
            elif line == "m":
                f.write(b"CW\n500\n")
            elif line.startswith("l "):
                f.write(f"{self.state[line.split()[1]]}\n".encode())
            elif line.startswith("F "):
                self.state["freq"] = int(line.split()[1])
                f.write(b"RPRT 0\n")
            elif line.startswith("L XYZ"):
                f.write(b"RPRT -1\n")
            else:
                f.write(b"RPRT 0\n")


def test_hamlib_client_driver_against_mock_rigctld():
    srv = MockRigctld()
    srv.start()
    drv = HamlibDriver(RIG_PROFILES["FTDX10"], spawn=False, tcp_port=srv.port)
    drv.connect()
    try:
        assert drv.state.freq_a == 14025000 and drv.state.wpm == 24 and drv.state.mode == "CW"
        drv.set_freq(7030000)
        assert srv.state["freq"] == 7030000
        drv.send_cw_chunk("cq test")
        drv.stop_cw()
        drv.set_break_in("Full")
        time.sleep(0.05)
        assert "b CQ TEST" in srv.lines
        assert "\\stop_morse" in srv.lines
        assert "U FBKIN 1" in srv.lines
        with pytest.raises(RigError):
            drv._c().cmd("L XYZ 1")
    finally:
        drv.disconnect()


def test_rigctld_command_lines():
    p = RigctldProcess(RIG_PROFILES["IC-7300MK2"], "COM5", 115200, 0xB6)
    cmd = p.command_line("rigctld.exe", 3094)
    assert cmd[:7] == ["rigctld.exe", "-m", "3094", "-r", "COM5", "-s", "115200"]
    assert "-c" in cmd and cmd[cmd.index("-c") + 1] == "0xB6"
    y = RigctldProcess(RIG_PROFILES["FTDX10"], "COM7", 38400).command_line("rigctld.exe", 1042)
    assert "--set-conf=stop_bits=2" in y and "-c" not in y


def test_resolve_model_number_falls_back(monkeypatch):
    import morsemate.rig.hamlib as hl
    monkeypatch.setattr(hl, "rigctl_path", lambda: None)
    assert resolve_model_number(RIG_PROFILES["FT-710"]) == 1049


# ------------------------------------------------------------------ DTR / RTS keying
@pytest.mark.parametrize("line", ["DTR", "RTS"])
def test_line_keyer_timing_and_abort(mock_serial, line):
    port = mock_serial()
    k = LineKeyer(port, line)
    k.log.clear()
    assert k.send("E E", 40)          # dit = 30 ms
    downs = [t for s, t in k.log if s]
    ups = [t for s, t in k.log if not s]
    assert len(downs) == 2
    mark = ups[0] - downs[0]
    assert mark == pytest.approx(0.030, abs=0.008)
    assert (port.dtr if line == "DTR" else port.rts) is False
    t = threading.Thread(target=k.send, args=("PARIS PARIS PARIS", 20))
    t.start()
    time.sleep(0.15)
    k.abort()
    t.join(1)
    assert not t.is_alive()
    assert (port.dtr if line == "DTR" else port.rts) is False
