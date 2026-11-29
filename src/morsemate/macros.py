"""Macro tag substitution."""
from __future__ import annotations

import re

TAGS = {
    "{MYCALL}": "Your callsign (Settings > Station)",
    "{MYNAME}": "Your name",
    "{MYQTH}": "Your QTH",
    "{MYGRID}": "Your grid square",
    "{HISCALL}": "Callsign in the logger",
    "{RST}": "RST sent (logger)",
    "{NAME}": "Other operator's name (logger)",
    "{QTH}": "Other operator's QTH (logger)",
    "{EXCH}": "Contest exchange / serial",
    "{RIG}": "Your rig description",
}


def expand(template: str, values: dict[str, str]) -> str:
    def repl(m: re.Match) -> str:
        key = m.group(0).upper()
        return str(values.get(key, m.group(0)))
    out = re.sub(r"\{[A-Za-z]+\}", repl, template)
    return " ".join(out.split())
