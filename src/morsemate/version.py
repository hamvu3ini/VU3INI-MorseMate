"""Version information read from the central version.json."""
from __future__ import annotations

import json

from .paths import resource

APP_NAME = "VU3INI MorseMate"
VERSION = "1.0.0"
BUILD_DATE = ""

try:
    _data = json.loads(resource("version.json").read_text(encoding="utf-8"))
    APP_NAME = _data.get("name", APP_NAME)
    VERSION = _data.get("version", VERSION)
    BUILD_DATE = _data.get("build_date", BUILD_DATE)
except (OSError, ValueError):
    pass

AUTHOR = "Sasanka Boruah"
CALLSIGN = "VU3INI"
CONTACT_EMAIL = "hamvu3ini@gmail.com"
FOOTER_TEXT = "By Sasanka Boruah -VU3INI"
