"""Optional online model / software update checker (never required).

* Software: compares version.json against the latest GitHub release of the
  MorseMate repository (if published).
* Models: compares SHA-256 of the bundled DeepCW models with the upstream
  e04/deepcw-engine files and downloads newer ones into the user model folder
  (bundled models stay untouched; user copies override them).
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .paths import find_model, user_models_dir
from .version import VERSION

MODEL_FILES = ("model.onnx", "model.onnx.json", "model_narrow.onnx", "model_narrow.onnx.json")
RAW_BASE = "https://raw.githubusercontent.com/e04/deepcw-engine/main/"
RELEASES_API = "https://api.github.com/repos/hamvu3ini/VU3INI-MorseMate/releases/latest"


@dataclass
class UpdateResult:
    ok: bool
    message: str
    software_latest: str = ""
    models_changed: tuple[str, ...] = ()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"VU3INI-MorseMate/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https only
        return resp.read()


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.lstrip("v").split(".")[:3] if x.isdigit())


def check(offline_lock: bool, download_models: bool = False, fetch=_get) -> UpdateResult:
    if offline_lock:
        return UpdateResult(False, "Offline mode lock is on - no network access attempted.")
    msgs = []
    latest = ""
    try:
        data = json.loads(fetch(RELEASES_API))
        latest = str(data.get("tag_name", "")).lstrip("v")
        if latest and version_tuple(latest) > version_tuple(VERSION):
            msgs.append(f"MorseMate {latest} is available (you have {VERSION}).")
        elif latest:
            msgs.append(f"MorseMate {VERSION} is up to date.")
    except Exception as exc:  # noqa: BLE001
        msgs.append(f"Software check unavailable ({exc.__class__.__name__}).")
    changed = []
    try:
        for name in MODEL_FILES:
            remote = fetch(RAW_BASE + name, timeout=60)
            local = find_model(name)
            if not local.exists() or hashlib.sha256(remote).hexdigest() != sha256(local):
                changed.append(name)
                if download_models:
                    (user_models_dir() / name).write_bytes(remote)
        if changed:
            verb = "downloaded" if download_models else "available"
            msgs.append(f"DeepCW model update {verb}: {', '.join(changed)}.")
        else:
            msgs.append("DeepCW models are current.")
    except Exception as exc:  # noqa: BLE001
        msgs.append(f"Model check unavailable ({exc.__class__.__name__}).")
        return UpdateResult(False, " ".join(msgs), latest, tuple(changed))
    return UpdateResult(True, " ".join(msgs), latest, tuple(changed))
