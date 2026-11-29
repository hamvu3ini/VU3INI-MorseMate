"""Extensible JSON locale files: add ``locales/<code>.json`` with the same keys."""
from __future__ import annotations

import json

from .paths import locales_dir, user_data_dir

_strings: dict[str, str] = {}
_fallback: dict[str, str] = {}


def available_languages() -> dict[str, str]:
    langs = {}
    for d in (locales_dir(), user_data_dir() / "locales"):
        if d.exists():
            for f in sorted(d.glob("*.json")):
                try:
                    langs[f.stem] = json.loads(f.read_text(encoding="utf-8")).get("_language", f.stem)
                except (OSError, ValueError):
                    pass
    return langs or {"en": "English"}


def load(code: str = "en") -> None:
    global _strings, _fallback
    def read(c: str) -> dict:
        for d in (user_data_dir() / "locales", locales_dir()):
            f = d / f"{c}.json"
            if f.exists():
                try:
                    return json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return {}
        return {}
    _fallback = read("en")
    _strings = read(code) if code != "en" else _fallback


def tr(key: str, default: str | None = None) -> str:
    return _strings.get(key) or _fallback.get(key) or default or key
