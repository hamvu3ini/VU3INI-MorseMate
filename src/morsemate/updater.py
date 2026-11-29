"""Software and model updates from GitHub (always optional; honours the offline lock).

Software updates come from https://github.com/<repo> (default hamvu3ini/VU3INI-MorseMate):

* **Installed copy** (Setup wizard / frozen exe): the latest GitHub *Release* must carry the installer
  archive ``VU3INI_MorseMate_v<ver>.zip`` (made by build_release.py) or a ``..._Setup_v<ver>.exe``. The
  file is downloaded, checked against GitHub's SHA-256 digest and the SHA256SUMS.txt inside the zip, and
  the new Setup is started silently over the old install (settings, logs and macros live in %APPDATA% /
  Documents and are kept). The app then closes and the installer starts the new version.
* **Source copy with .git** (cloned repository): ``git pull --ff-only``.
* **Source copy without .git** (zip + Run_MorseMate.bat): the release source archive (or the ``main``
  branch when no release exists yet) is downloaded and copied over the program files; ``.venv``,
  build output and user data are never touched. Run_MorseMate.bat installs new packages if
  requirements.txt changed.

Models: newer DeepCW models from e04/deepcw-engine go to the user model folder (bundled ones stay).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .paths import app_root, find_model, user_models_dir
from .version import VERSION

DEFAULT_REPO = "hamvu3ini/VU3INI-MorseMate"
MODEL_FILES = ("model.onnx", "model.onnx.json", "model_narrow.onnx", "model_narrow.onnx.json")
RAW_BASE = "https://raw.githubusercontent.com/e04/deepcw-engine/main/"
API = "https://api.github.com/repos/{repo}"
# never overwritten / deleted by a source update
PROTECTED = (".venv", ".git", "dist", "build", "vendor", "installer/drivers", "__pycache__")
INSTALLER_ZIP_RE = re.compile(r"^VU3INI_MorseMate_v(\d+\.\d+\.\d+)\.zip$", re.I)
INSTALLER_EXE_RE = re.compile(r"^VU3INI_MorseMate_Setup_v(\d+\.\d+\.\d+)\.exe$", re.I)

Fetch = Callable[..., bytes]


class UpdateError(Exception):
    pass


# --------------------------------------------------------------------------- helpers
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"VU3INI-MorseMate/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https only
        return resp.read()


def version_tuple(v: str) -> tuple[int, ...]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def is_newer(latest: str, current: str = VERSION) -> bool:
    return version_tuple(latest) > version_tuple(current)


def install_kind(root: Path | None = None) -> str:
    """'installer' (frozen exe), 'git' (git checkout) or 'source' (unzipped project)."""
    if getattr(sys, "frozen", False):
        return "installer"
    root = Path(root or app_root())
    if (root / ".git").exists() and shutil.which("git"):
        return "git"
    return "source"


# --------------------------------------------------------------------------- release info
@dataclass
class Asset:
    name: str
    url: str
    size: int = 0
    digest: str = ""            # "sha256:<hex>" when GitHub provides it


@dataclass
class UpdateInfo:
    current: str = VERSION
    latest: str = ""
    tag: str = ""
    notes: str = ""
    html_url: str = ""
    source_url: str = ""
    installer: Asset | None = None
    from_release: bool = True
    kind: str = "source"
    error: str = ""

    @property
    def available(self) -> bool:
        return bool(self.latest) and is_newer(self.latest, self.current) and not self.error

    @property
    def can_install(self) -> bool:
        if not self.available:
            return False
        if self.kind == "installer":
            return self.installer is not None
        return bool(self.source_url) or self.kind == "git"

    def summary(self) -> str:
        if self.error:
            return f"Update check failed: {self.error}"
        if not self.latest:
            return "No published version found on GitHub yet."
        if not self.available:
            return f"MorseMate {self.current} is up to date (latest on GitHub: {self.latest})."
        if self.kind == "installer" and self.installer is None:
            return (f"MorseMate {self.latest} is on GitHub, but its release has no installer attached yet - "
                    "download it from the GitHub page.")
        return f"MorseMate {self.latest} is available (you have {self.current})."


def check_software(repo: str = DEFAULT_REPO, offline_lock: bool = False, fetch: Fetch = _get,
                   kind: str | None = None) -> UpdateInfo:
    info = UpdateInfo(kind=kind or install_kind())
    if offline_lock:
        info.error = "offline mode lock is on (Settings > Audio & Decoder)"
        return info
    base = API.format(repo=repo)
    try:
        rel = json.loads(fetch(base + "/releases/latest"))
        info.tag = str(rel.get("tag_name", ""))
        info.latest = ".".join(map(str, version_tuple(info.tag))) if version_tuple(info.tag) != (0, 0, 0) else ""
        info.notes = rel.get("body") or ""
        info.html_url = rel.get("html_url") or f"https://github.com/{repo}/releases"
        info.source_url = rel.get("zipball_url") or f"https://github.com/{repo}/archive/refs/tags/{info.tag}.zip"
        assets = [Asset(a.get("name", ""), a.get("browser_download_url", ""), int(a.get("size") or 0),
                        a.get("digest") or "") for a in rel.get("assets", [])]
        info.installer = next((a for a in assets if INSTALLER_ZIP_RE.match(a.name)), None) or \
            next((a for a in assets if INSTALLER_EXE_RE.match(a.name)), None)
        return info
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            info.error = f"GitHub returned HTTP {exc.code}"
            return info
    except Exception as exc:  # noqa: BLE001 - offline, DNS, timeout...
        info.error = f"cannot reach GitHub ({exc.__class__.__name__})"
        return info
    # No release published yet: source copies can still follow the main branch.
    info.from_release = False
    try:
        data = json.loads(fetch(f"https://raw.githubusercontent.com/{repo}/main/version.json"))
        info.latest = str(data.get("version", ""))
        info.tag = "main"
        info.html_url = f"https://github.com/{repo}"
        info.source_url = f"https://github.com/{repo}/archive/refs/heads/main.zip"
        info.notes = "Latest code on the main branch (no release published yet)."
    except Exception as exc:  # noqa: BLE001
        info.error = f"cannot read version from GitHub ({exc.__class__.__name__})"
    return info


# --------------------------------------------------------------------------- download & verify
def download(url: str, dest: Path, progress: Callable[[int, int], None] | None = None,
             cancel: threading.Event | None = None, timeout: float = 60) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": f"VU3INI-MorseMate/{VERSION}",
                                               "Accept": "application/octet-stream"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:  # noqa: S310
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise UpdateError("download cancelled")
            block = resp.read(1 << 16)
            if not block:
                break
            fh.write(block)
            done += len(block)
            if progress:
                progress(done, total)
    tmp.replace(dest)
    return dest


def verify_digest(path: Path, digest: str) -> bool:
    """True if ``digest`` ('sha256:<hex>') matches, or if GitHub gave no digest."""
    if not digest:
        return True
    algo, _, value = digest.partition(":")
    if algo.lower() != "sha256" or not value:
        return True
    return sha256(path).lower() == value.lower()


def prepare_installer(downloaded: Path, workdir: Path | None = None) -> Path:
    """Return the Setup .exe ready to run (extracted from the release zip and checksum-verified)."""
    downloaded = Path(downloaded)
    if downloaded.suffix.lower() == ".exe":
        return downloaded
    workdir = Path(workdir or tempfile.mkdtemp(prefix="morsemate_update_"))
    workdir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(downloaded) as zf:
        names = zf.namelist()
        setup = next((n for n in names if INSTALLER_EXE_RE.match(os.path.basename(n))), None)
        if not setup:
            raise UpdateError("the release zip does not contain VU3INI_MorseMate_Setup_v*.exe")
        target = workdir / os.path.basename(setup)
        target.write_bytes(zf.read(setup))
        sums_name = next((n for n in names if os.path.basename(n).upper() == "SHA256SUMS.TXT"), None)
        if sums_name:
            sums = {}
            for line in zf.read(sums_name).decode("utf-8", "replace").splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    sums[parts[-1].lstrip("*")] = parts[0].lower()
            want = sums.get(target.name)
            if want and sha256(target) != want:
                target.unlink(missing_ok=True)
                raise UpdateError("installer checksum does not match SHA256SUMS.txt - download corrupted")
    return target


def launch_installer(setup: Path) -> subprocess.Popen:
    """Start the Inno Setup installer silently; it closes MorseMate, upgrades it and relaunches it."""
    args = [str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(args, creationflags=flags, close_fds=True)


def _is_protected(rel: str) -> bool:
    rel = rel.replace("\\", "/").strip("/")
    if "__pycache__" in rel.split("/"):
        return True
    return any(rel == p or rel.startswith(p + "/") for p in PROTECTED)


def apply_source_archive(archive: Path | bytes, root: Path | None = None) -> list[str]:
    """Copy the files of a GitHub source zip (one top-level folder) over ``root``.

    Returns the list of files written. Protected folders are never touched and paths that would escape
    ``root`` (zip-slip) are rejected."""
    root = Path(root or app_root()).resolve()
    data = archive if isinstance(archive, bytes) else Path(archive).read_bytes()
    written: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        if not members:
            raise UpdateError("source archive is empty")
        tops = {m.filename.split("/", 1)[0] for m in members}
        strip = len(tops) == 1 and all("/" in m.filename for m in members)
        new_files = {}
        for m in members:
            rel = m.filename.split("/", 1)[1] if strip else m.filename
            if not rel or _is_protected(rel):
                continue
            target = (root / rel).resolve()
            if root not in target.parents:
                raise UpdateError(f"unsafe path in archive: {m.filename}")
            new_files[target] = (rel, m)
        if not any(r == "version.json" for r, _ in new_files.values()) or \
                not any(r.startswith("src/morsemate/") for r, _ in new_files.values()):
            raise UpdateError("this does not look like a MorseMate source archive")
        for target, (rel, m) in new_files.items():
            content = zf.read(m)
            if target.exists() and target.read_bytes() == content:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".new")
            tmp.write_bytes(content)
            tmp.replace(target)
            written.append(rel)
    return written


def git_pull(root: Path | None = None) -> str:
    root = Path(root or app_root())
    flags = 0x08000000 if os.name == "nt" else 0
    out = subprocess.run(["git", "-C", str(root), "pull", "--ff-only"], capture_output=True, text=True,
                         timeout=180, creationflags=flags)
    if out.returncode != 0:
        raise UpdateError((out.stderr or out.stdout).strip()[:400] or "git pull failed")
    return out.stdout.strip()


def apply_update(info: UpdateInfo, workdir: Path | None = None, progress=None, cancel=None,
                 root: Path | None = None, launch: bool = True) -> str:
    """Download and apply ``info``. Returns a message; for installer copies the Setup has been started."""
    if not info.can_install:
        raise UpdateError(info.summary())
    workdir = Path(workdir or tempfile.mkdtemp(prefix="morsemate_update_"))
    if info.kind == "installer":
        dest = download(info.installer.url, workdir / info.installer.name, progress, cancel)
        if not verify_digest(dest, info.installer.digest):
            dest.unlink(missing_ok=True)
            raise UpdateError("downloaded file does not match GitHub's SHA-256 digest - try again")
        setup = prepare_installer(dest, workdir)
        if launch:
            launch_installer(setup)
        return f"Installing MorseMate {info.latest} - the program will restart automatically."
    if info.kind == "git":
        out = git_pull(root)
        return f"Updated with git: {out or 'done'}. Restart MorseMate to use version {info.latest}."
    dest = download(info.source_url, workdir / f"MorseMate_{info.tag or info.latest}_source.zip", progress, cancel)
    files = apply_source_archive(dest, root)
    return f"Updated {len(files)} file(s) to version {info.latest}. Restart MorseMate to finish."


def restart_source_app(root: Path | None = None) -> None:
    """Relaunch through Run_MorseMate.bat (installs new packages if requirements changed)."""
    root = Path(root or app_root())
    bat = root / "Run_MorseMate.bat"
    if os.name == "nt" and bat.exists():
        subprocess.Popen(["cmd", "/c", "start", "", str(bat)], cwd=str(root), creationflags=0x08000000)
    else:
        env = dict(os.environ, PYTHONPATH=str(root / "src"))
        subprocess.Popen([sys.executable, "-m", "morsemate"], cwd=str(root), env=env)


# --------------------------------------------------------------------------- models (+ legacy summary)
@dataclass
class UpdateResult:
    ok: bool
    message: str
    software_latest: str = ""
    models_changed: tuple[str, ...] = field(default_factory=tuple)


def check(offline_lock: bool, download_models: bool = False, fetch: Fetch = _get,
          repo: str = DEFAULT_REPO) -> UpdateResult:
    """Software summary + DeepCW model check (used by Settings > Audio > Check for updates)."""
    if offline_lock:
        return UpdateResult(False, "Offline mode lock is on - no network access attempted.")
    sw = check_software(repo, False, fetch)
    msgs = [sw.summary()]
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
        return UpdateResult(False, " ".join(msgs), sw.latest, tuple(changed))
    return UpdateResult(True, " ".join(msgs), sw.latest, tuple(changed))


# --------------------------------------------------------------------------- command line
def cli(repo: str = DEFAULT_REPO, assume_yes: bool = False) -> int:
    """``python -m morsemate --update`` (used by Update_MorseMate.bat)."""
    from .config import load_settings
    s = load_settings()
    info = check_software(s.update_repo or repo, s.offline_lock)
    print(info.summary())
    if not info.can_install:
        return 0 if not info.error else 1
    if not assume_yes:
        if input(f"Install MorseMate {info.latest} now? [Y/n] ").strip().lower() not in ("", "y", "yes"):
            return 0

    def bar(done: int, total: int) -> None:
        if total:
            print(f"\r  downloading {done * 100 // total:3d}%  ({done // 1024} KB)", end="", flush=True)
    try:
        print(apply_update(info, progress=bar))
    except UpdateError as exc:
        print(f"\nUpdate failed: {exc}")
        return 1
    return 0
