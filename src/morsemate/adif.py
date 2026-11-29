"""Minimal ADIF 3.1 QSO logger."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

from .version import APP_NAME, VERSION

CALL_RE = re.compile(r"\b(?=[A-Z0-9/]*\d)(?=[A-Z0-9/]*[A-Z])[A-Z0-9]{1,3}\d{1,4}[A-Z]{1,4}(?:/[A-Z0-9]{1,4})?\b")
RST_RE = re.compile(r"\b([1-5][1-9N][1-9N])\b")


def band_for(freq_hz: int) -> str:
    mhz = freq_hz / 1e6
    bands = [(1.8, 2.0, "160m"), (3.5, 4.0, "80m"), (5.3, 5.41, "60m"), (7.0, 7.3, "40m"), (10.1, 10.15, "30m"),
             (14.0, 14.35, "20m"), (18.068, 18.168, "17m"), (21.0, 21.45, "15m"), (24.89, 24.99, "12m"),
             (28.0, 29.7, "10m"), (50.0, 54.0, "6m")]
    for lo, hi, b in bands:
        if lo <= mhz <= hi:
            return b
    return ""


def normalise_rst(rst: str) -> str:
    return rst.upper().replace("N", "9").replace("T", "0")


def find_callsigns(text: str) -> list[str]:
    return CALL_RE.findall(text.upper())


def find_rst(text: str) -> str | None:
    m = RST_RE.search(text.upper())
    return normalise_rst(m.group(1)) if m else None


@dataclass
class Qso:
    call: str
    freq_hz: int = 0
    rst_sent: str = "599"
    rst_rcvd: str = "599"
    name: str = ""
    qth: str = ""
    gridsquare: str = ""
    comment: str = ""
    mode: str = "CW"
    time_on: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc))
    station_callsign: str = ""
    my_gridsquare: str = ""

    def adif(self) -> str:
        def f(tag: str, value: str) -> str:
            value = str(value)
            return f"<{tag}:{len(value.encode('utf-8'))}>{value} " if value else ""
        t = self.time_on.astimezone(dt.timezone.utc)
        rec = (f("CALL", self.call.upper()) + f("QSO_DATE", t.strftime("%Y%m%d")) + f("TIME_ON", t.strftime("%H%M%S"))
               + f("MODE", self.mode) + (f("FREQ", f"{self.freq_hz / 1e6:.6f}") if self.freq_hz else "")
               + f("BAND", band_for(self.freq_hz)) + f("RST_SENT", self.rst_sent) + f("RST_RCVD", self.rst_rcvd)
               + f("NAME", self.name) + f("QTH", self.qth) + f("GRIDSQUARE", self.gridsquare)
               + f("COMMENT", self.comment) + f("STATION_CALLSIGN", self.station_callsign)
               + f("MY_GRIDSQUARE", self.my_gridsquare))
        return rec + "<EOR>\n"


def header() -> str:
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d %H%M%S")
    return (f"{APP_NAME} ADIF export\n<ADIF_VER:5>3.1.4 <PROGRAMID:{len(APP_NAME)}>{APP_NAME} "
            f"<PROGRAMVERSION:{len(VERSION)}>{VERSION} <CREATED_TIMESTAMP:15>{now} <EOH>\n")


class AdifLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text(header(), encoding="utf-8")

    def append(self, qso: Qso) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(qso.adif())

    def records(self) -> list[dict[str, str]]:
        text = self.path.read_text(encoding="utf-8")
        body = text.split("<EOH>", 1)[-1]
        out = []
        for rec in re.split(r"<EOR>", body, flags=re.I):
            fields_ = {}
            pos = 0
            while True:
                m = re.compile(r"<(\w+):(\d+)(?::\w)?>").search(rec, pos)
                if not m:
                    break
                n = int(m.group(2))
                fields_[m.group(1).upper()] = rec[m.end():m.end() + n]
                pos = m.end() + n
            if fields_:
                out.append(fields_)
        return out
