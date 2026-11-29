"""Serial port discovery with Icom / Yaesu (Silicon Labs) hints."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PortInfo:
    device: str
    description: str
    hwid: str
    role_hint: str = ""     # "CAT", "Keying" or ""

    def label(self) -> str:
        hint = f" [{self.role_hint}]" if self.role_hint else ""
        return f"{self.device} - {self.description}{hint}"


def _hint(desc: str, hwid: str) -> str:
    d = desc.lower()
    h = hwid.upper()
    if "enhanced" in d:
        return "CAT"
    if "standard" in d:
        return "Keying"
    if "10C4:EA60" in h or "cp210" in d or "icom" in d:
        return "CAT"
    return ""


def scan_ports() -> list[PortInfo]:
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in sorted(list_ports.comports(), key=lambda p: p.device):
        out.append(PortInfo(p.device, p.description or "", p.hwid or "", _hint(p.description or "", p.hwid or "")))
    return out


def suggest_ports(ports: list[PortInfo]) -> tuple[str, str]:
    """Return (primary CAT port, secondary keying port) guesses."""
    cat = next((p.device for p in ports if p.role_hint == "CAT"), ports[0].device if ports else "")
    key = next((p.device for p in ports if p.role_hint == "Keying" and p.device != cat), "")
    return cat, key
