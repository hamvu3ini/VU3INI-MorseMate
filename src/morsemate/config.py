"""Persistent settings (JSON in the user data folder)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .paths import documents_dir, user_data_dir

DEFAULT_MACROS = [
    ("CQ", "CQ CQ CQ DE {MYCALL} {MYCALL} K"),
    ("Answer", "{HISCALL} DE {MYCALL} {MYCALL} K"),
    ("Report", "{HISCALL} DE {MYCALL} TNX FER CALL UR RST {RST} {RST} NAME {MYNAME} QTH {MYQTH} HW? {HISCALL} DE {MYCALL} K"),
    ("TU 73", "{HISCALL} DE {MYCALL} TNX FER QSO {NAME} 73 <SK> {HISCALL} DE {MYCALL} TU"),
    ("Exchange", "{HISCALL} {RST} {EXCH}"),
    ("TU QRZ", "TU {MYCALL}"),
    ("AGN?", "AGN?"),
    ("My call", "{MYCALL}"),
    ("His call", "{HISCALL}"),
    ("QRL?", "QRL?"),
    ("Rig", "RIG {RIG} PWR 100W ANT DIPOLE"),
    ("73", "73 ES GUD DX <SK>"),
]

from .timefmt import TIME_FORMATS as TIMESTAMP_FORMATS  # noqa: E402

LEGACY_TIMESTAMP = {"UTC ISO-8601": ("ISO-8601 date + time", "UTC"), "UTC HH:MM:SS": ("HH:MM:SS (24 h)", "UTC"),
                    "Local 24h": ("HH:MM:SS (24 h)", "System"), "Local 12h": ("hh:mm:ss AM/PM (12 h)", "System")}
COLOR_MAPS = ("Viridis", "Magma", "Classic Amber", "Monochrome Green")
MODEL_CHOICES = ("Standard model.onnx", "Narrow/Fast model_narrow.onnx", "ggmorse DSP fallback")


@dataclass
class Settings:
    # radio
    rig: str = "FTDX10"
    backend: str = "Native (pyserial)"           # or "Hamlib rigctld"
    civ_address: int = 0x94
    baud: int = 38400
    keying: str = "Native CAT/CI-V Text"         # DTR | RTS
    primary_port: str = ""
    secondary_port: str = ""
    lead_ms: int = 0
    tail_ms: int = 0
    poll_ms: int = 700
    swr_test_power_w: int = 10
    swr_test_seconds: float = 3.0
    swr_trip: float = 3.0
    confirm_tx_tests: bool = True
    yaesu_fil1: int = 13
    yaesu_fil2: int = 10
    yaesu_fil3: int = 5
    # audio & decoder
    input_device: str = ""
    output_device: str = ""
    host_api: str = "Windows WASAPI"
    sample_rate: int = 48000
    model: str = "Standard model.onnx"
    pitch_hz: int = 600
    bandwidth_hz: int = 250
    nr_enabled: bool = False
    nr_level: int = 70
    nr_to_decoder: bool = False
    nr_monitor: bool = False
    confidence_threshold: float = 0.0
    beam_width: int = 0
    skimmer_channels: int = 0
    offline_lock: bool = False
    update_url: str = "https://api.github.com/repos/e04/deepcw-engine/commits?per_page=1"
    update_repo: str = "hamvu3ini/VU3INI-MorseMate"
    check_updates_startup: bool = True
    last_update_check: str = ""
    skipped_version: str = ""
    # compute
    compute_mode: str = "Auto"
    cuda_device: int = 0
    cpu_threads: int = 0
    oom_fallback: bool = True
    # station
    callsign: str = "VU3INI"
    name: str = "SASANKA"
    grid: str = ""
    qth: str = ""
    exchange: str = "001"
    rig_desc: str = "FTDX10"
    language: str = "en"
    show_prosigns: bool = True
    wabun: bool = False
    # appearance
    theme: str = "Dark"
    rx_font: str = "Consolas"
    tx_font: str = "Consolas"
    font_size: int = 14
    tentative_color: str = "#7c8794"
    confirmed_color: str = "#ffd27a"
    colormap: str = "Classic Amber"
    # storage
    adif_dir: str = ""
    transcript_dir: str = ""
    wav_dir: str = ""
    timestamp_format: str = "HH:MM:SS (24 h)"
    timestamp_zone: str = "UTC"                  # "UTC", "System", IANA name (e.g. Asia/Kolkata) or "UTC+05:30"
    timestamp_tx: bool = True
    autosave_transcript: bool = True
    # misc
    wpm: int = 20
    break_in: str = "Semi"
    macros: list = field(default_factory=lambda: [list(m) for m in DEFAULT_MACROS])
    window_geometry: str = ""

    def __post_init__(self) -> None:
        docs = documents_dir()
        self.adif_dir = self.adif_dir or str(docs / "ADIF")
        self.transcript_dir = self.transcript_dir or str(docs / "Transcripts")
        self.wav_dir = self.wav_dir or str(docs / "Recordings")

    @property
    def yaesu_widths(self) -> dict[int, int]:
        return {1: self.yaesu_fil1, 2: self.yaesu_fil2, 3: self.yaesu_fil3}


def settings_path() -> Path:
    return user_data_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    path = path or settings_path()
    s = Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return s
    valid = {f.name: f for f in fields(Settings)}
    for k, v in data.items():
        if k in valid:
            default = getattr(s, k)
            if isinstance(default, bool) and not isinstance(v, bool):
                continue
            if isinstance(default, (int, float)) and not isinstance(default, bool) and not isinstance(v, (int, float)):
                continue
            setattr(s, k, v)
    if not isinstance(s.macros, list) or len(s.macros) != 12 or \
            not all(isinstance(m, list) and len(m) == 2 for m in s.macros):
        s.macros = [list(m) for m in DEFAULT_MACROS]
    if s.timestamp_format in LEGACY_TIMESTAMP:          # settings saved by v1.0.x
        s.timestamp_format, zone = LEGACY_TIMESTAMP[s.timestamp_format]
        if "timestamp_zone" not in data:
            s.timestamp_zone = zone
    if s.timestamp_format not in TIMESTAMP_FORMATS:
        s.timestamp_format = TIMESTAMP_FORMATS[0]
    return s


def save_settings(s: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    tmp.replace(path)
