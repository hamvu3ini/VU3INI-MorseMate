#!/usr/bin/env python3
"""VU3INI MorseMate - release builder.

Run on Windows 10/11 x64 with Python 3.11-3.13 installed:

    py -3.12 build_release.py                 # GPU (CUDA) build, version from version.json
    py -3.12 build_release.py --flavor cpu    # smaller CPU-only build
    py -3.12 build_release.py --bump patch    # 1.0.0 -> 1.0.1, then build
    py -3.12 build_release.py --bump minor --bump-only

Steps
  1. (optional) bump version.json
  2. create an isolated build venv and vendor every wheel into vendor/wheels (offline re-builds)
  3. vendor offline binaries: DeepCW models, Hamlib 4.7.2 Windows build, HamNoise DLL, CP210x driver
  4. generate installer artwork (circular VU3INI logo), licence texts and EXE version resource
  5. run the pytest verification gate - packaging stops if any test fails
  6. PyInstaller onedir build, then a headless --selftest of the frozen exe
  7. write the offline dependency verification manifest (SHA-256 of every bundled file)
  8. compile the Inno Setup GUI installer  ->  dist/installer/VU3INI_MorseMate_Setup_v<ver>.exe
  9. SHA256SUMS.txt + dist/VU3INI_MorseMate_v<ver>.zip
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import textwrap
import urllib.request
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "version.json"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
VENDOR = ROOT / "vendor"
INSTALLER = ROOT / "installer"
IS_WIN = os.name == "nt"

HAMLIB_VERSION = "4.7.2"
HAMLIB_URL = f"https://github.com/Hamlib/Hamlib/releases/download/{HAMLIB_VERSION}/hamlib-w64-{HAMLIB_VERSION}.zip"
DEEPCW_RAW = "https://raw.githubusercontent.com/e04/deepcw-engine/main/"
MODEL_FILES = ("model.onnx", "model.onnx.json", "model_narrow.onnx", "model_narrow.onnx.json", "LICENSE")
CP210X_URL = "https://www.silabs.com/documents/public/software/CP210x_Universal_Windows_Driver.zip"
ISCC_CANDIDATES = [r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe",
                   os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe")]


# --------------------------------------------------------------------------- helpers
def step(msg: str) -> None:
    print(f"\n=== {msg} ===", flush=True)


def run(cmd: list[str], **kw) -> None:
    print("  $", " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path, timeout: int = 120) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "VU3INI-MorseMate-build"})
    with urllib.request.urlopen(req, timeout=timeout) as r, dest.open("wb") as fh:  # noqa: S310
        shutil.copyfileobj(r, fh)
    return dest


# --------------------------------------------------------------------------- version
def read_version() -> dict:
    return json.loads(VERSION_FILE.read_text(encoding="utf-8"))


def bump_version(part: str, today: str | None = None) -> str:
    data = read_version()
    major, minor, patch = (int(x) for x in data["version"].split("."))
    if part == "major":
        major, minor, patch = major + 1, 0, 0
    elif part == "minor":
        minor, patch = minor + 1, 0
    elif part == "patch":
        patch += 1
    else:
        raise ValueError("bump must be patch, minor or major")
    data["version"] = f"{major}.{minor}.{patch}"
    data["build_date"] = today or dt.date.today().isoformat()
    VERSION_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data["version"]


def stamp_build_date() -> None:
    data = read_version()
    data["build_date"] = dt.date.today().isoformat()
    VERSION_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- environment
def venv_python() -> Path:
    vdir = BUILD / "venv"
    py = vdir / ("Scripts/python.exe" if IS_WIN else "bin/python")
    if not py.exists():
        step("Creating isolated build virtual environment")
        venv.EnvBuilder(with_pip=True, clear=True).create(vdir)
        run([py, "-m", "pip", "install", "--upgrade", "pip", "wheel"])
    return py


def install_requirements(py: Path, flavor: str, offline: bool) -> None:
    step(f"Vendoring Python wheels ({flavor} flavour) into vendor/wheels")
    wheels = VENDOR / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    reqs = [ROOT / ("requirements-gpu.txt" if flavor == "gpu" else "requirements.txt"), ROOT / "requirements-build.txt"]
    if not offline:
        for r in reqs:
            run([py, "-m", "pip", "download", "-r", r, "-d", wheels])
    # never mix the CPU and GPU onnxruntime packages
    other = "onnxruntime" if flavor == "gpu" else "onnxruntime-gpu"
    subprocess.run([str(py), "-m", "pip", "uninstall", "-y", other], check=False)
    for r in reqs:
        run([py, "-m", "pip", "install", "--no-index", "--find-links", wheels, "-r", r])


# --------------------------------------------------------------------------- offline binaries
def vendor_models(offline: bool) -> None:
    step("Verifying bundled DeepCW models (e04/deepcw-engine)")
    mdir = ROOT / "models"
    for name in MODEL_FILES:
        target = mdir / ("LICENSE-deepcw-engine.txt" if name == "LICENSE" else name)
        if target.exists():
            print(f"  ok   {target.name}  {sha256(target)[:16]}...")
            continue
        if offline:
            raise SystemExit(f"Missing {target} and --offline given")
        download(DEEPCW_RAW + name, target)


def vendor_hamlib(offline: bool) -> None:
    step(f"Verifying Hamlib {HAMLIB_VERSION} Windows binaries")
    hdir = ROOT / "bin" / "hamlib"
    if (hdir / "rigctld.exe").exists() and (hdir / "libhamlib-4.dll").exists():
        print(f"  ok   rigctld.exe {sha256(hdir / 'rigctld.exe')[:16]}...")
        return
    if offline:
        raise SystemExit("Hamlib binaries missing and --offline given")
    z = download(HAMLIB_URL, VENDOR / f"hamlib-w64-{HAMLIB_VERSION}.zip")
    hdir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(z) as zf:
        for n in zf.namelist():
            base = os.path.basename(n)
            if not base:
                continue
            if "/bin/" in n or base in ("COPYING.txt", "COPYING.LIB.txt", "LICENSE.txt", "AUTHORS.txt", "THANKS.txt"):
                (hdir / base).write_bytes(zf.read(n))


def vendor_hamnoise(rebuild: bool, py: Path) -> None:
    step("Verifying HamNoise denoiser library")
    dll = ROOT / "bin" / "hamnoise" / "hamnoise.dll"
    if dll.exists() and not rebuild:
        print(f"  ok   hamnoise.dll {sha256(dll)[:16]}...")
        return
    src = ROOT / "third_party" / "hamnoise"
    run([py, "-m", "pip", "install", "ziglang"])
    run([py, "-m", "ziglang", "cc", "-target", "x86_64-windows-gnu", "-O2", "-shared",
         f"-I{src / 'include'}", f"-I{src / 'generated'}", src / "hamnoise_shim.c",
         src / "src" / "denoise_audio.c", src / "src" / "denoise_gru.c", "-o", dll])


def vendor_cp210x(offline: bool, skip: bool) -> bool:
    step("Silicon Labs CP210x VCP driver (optional installer checkbox)")
    ddir = INSTALLER / "drivers" / "cp210x"
    if skip:
        print("  skipped (--no-cp210x)")
        return False
    if list(ddir.rglob("silabser.inf")):
        print("  ok   driver package present")
        return True
    if offline:
        print("  driver package not present; installer will be built without the driver option")
        return False
    try:
        z = download(CP210X_URL, VENDOR / "CP210x_Universal_Windows_Driver.zip")
        tmp = VENDOR / "cp210x_extract"
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(tmp)
        inf = next(tmp.rglob("silabser.inf"))
        shutil.rmtree(ddir, ignore_errors=True)
        shutil.copytree(inf.parent, ddir)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  WARNING: could not fetch CP210x driver ({exc}); building without the driver option")
        return False


# --------------------------------------------------------------------------- artwork & texts
def make_artwork(py: Path) -> None:
    step("Generating installer artwork (circular VU3INI logo) and licence texts")
    script = textwrap.dedent(r'''
        import sys
        from PIL import Image, ImageDraw, ImageFont
        root = sys.argv[1]
        src = Image.open(root + "/assets/vu3ini_logo.png").convert("RGBA")
        def circle(size, ring=(255, 179, 71, 255), bg=(255, 255, 255, 255)):
            s = size * 4
            im = Image.new("RGBA", (s, s), bg)
            im.alpha_composite(src.resize((s, s), Image.LANCZOS))
            mask = Image.new("L", (s, s), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, s - 1, s - 1), fill=255)
            out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
            out.paste(im, (0, 0), mask)
            ImageDraw.Draw(out).ellipse((3, 3, s - 4, s - 4), outline=ring, width=max(6, s // 36))
            return out.resize((size, size), Image.LANCZOS)
        # small header image (top-right of every wizard page): circle on the wizard's white
        for scale, name in ((1, "wizard_small.bmp"),):
            sz = 58 * scale
            canvas = Image.new("RGB", (sz, sz), (255, 255, 255))
            c = circle(sz - 4)
            canvas.paste(c, (2, 2), c)
            canvas.save(root + "/installer/" + name)
        # large welcome/finish banner 164x314: cover-image style gradient + circular logo
        W, H = 164, 314
        big = Image.new("RGB", (W, H))
        px = big.load()
        for y in range(H):
            for x in range(W):
                t = (x / W + y / H) / 2
                a = (11, 61, 145); b = (21, 101, 192); c2 = (123, 30, 30)
                col = [int(a[i] + (b[i] - a[i]) * min(1, t * 1.8)) if t < 0.55 else
                       int(b[i] + (c2[i] - b[i]) * ((t - 0.55) / 0.45)) for i in range(3)]
                px[x, y] = tuple(col)
        logo = circle(128, ring=(255, 207, 110, 255), bg=(255, 255, 255, 255))
        big.paste(logo, ((W - 128) // 2, 40), logo)
        d = ImageDraw.Draw(big)
        try:
            f1 = ImageFont.truetype("segoeuib.ttf", 17); f2 = ImageFont.truetype("segoeui.ttf", 11)
        except OSError:
            f1 = ImageFont.load_default(); f2 = ImageFont.load_default()
        for text, font, y, col in (("VU3INI", f1, 186, (255, 207, 110)), ("MorseMate", f1, 208, (255, 255, 255)),
                                   ("by Sasanka Boruah", f2, 250, (220, 232, 255)), ("VU3INI", f2, 266, (220, 232, 255))):
            w = d.textlength(text, font=font)
            d.text(((W - w) / 2, y), text, font=font, fill=col)
        big.save(root + "/installer/wizard_large.bmp")
        circle(256).save(root + "/assets/morsemate.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    ''')
    tmp = BUILD / "make_artwork.py"
    BUILD.mkdir(exist_ok=True)
    tmp.write_text(script, encoding="utf-8")
    run([py, tmp, ROOT.as_posix()])
    write_installer_texts()


def _html_to_text(html: str) -> str:
    import html as h
    import re
    t = re.sub(r"<li>", "  * ", html)
    t = re.sub(r"</p>|<br>|</li>|</ul>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = h.unescape(t)
    return "\n".join(line.strip() for line in t.splitlines()).strip() + "\n"


def write_installer_texts() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    import importlib
    legal = importlib.import_module("morsemate.ui.legal")
    (INSTALLER / "license_terms.txt").write_text(_html_to_text(legal.TERMS_HTML), encoding="utf-8-sig")
    (INSTALLER / "credits.txt").write_text(
        "VU3INI MorseMate\nCreated by Sasanka Boruah (VU3INI)\n\n" + _html_to_text(legal.CREDITS_HTML), encoding="utf-8-sig")


def write_version_resource(version: str) -> None:
    v = tuple(int(x) for x in version.split(".")) + (0,)
    BUILD.mkdir(exist_ok=True)
    (BUILD / "file_version_info.txt").write_text(textwrap.dedent(f"""\
        VSVersionInfo(
          ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                            subtype=0x0, date=(0, 0)),
          kids=[StringFileInfo([StringTable('040904B0', [
              StringStruct('CompanyName', 'Sasanka Boruah (VU3INI)'),
              StringStruct('FileDescription', 'VU3INI MorseMate - CW decoder, keyer and logger'),
              StringStruct('FileVersion', '{version}'),
              StringStruct('InternalName', 'VU3INI MorseMate'),
              StringStruct('LegalCopyright', 'Copyright (C) 2026 Sasanka Boruah - VU3INI'),
              StringStruct('OriginalFilename', 'VU3INI MorseMate.exe'),
              StringStruct('ProductName', 'VU3INI MorseMate'),
              StringStruct('ProductVersion', '{version}')])]),
                VarFileInfo([VarStruct('Translation', [1033, 1200])])]
        )
        """), encoding="utf-8")


# --------------------------------------------------------------------------- gates & builds
def run_tests(py: Path) -> None:
    step("Running pytest verification gate (all tests must pass)")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run([str(py), "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"], cwd=ROOT, env=env)
    if result.returncode != 0:
        raise SystemExit("TEST GATE FAILED - packaging aborted. Fix the failing tests and re-run.")


def pyinstaller(py: Path) -> Path:
    step("Building the application with PyInstaller")
    shutil.rmtree(DIST / "VU3INI MorseMate", ignore_errors=True)
    run([py, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST, "--workpath", BUILD / "pyinstaller",
         ROOT / "MorseMate.spec"])
    app = DIST / "VU3INI MorseMate"
    if not app.exists():
        raise SystemExit("PyInstaller did not produce the application folder")
    return app


def frozen_selftest(app: Path) -> dict:
    step("Self-test of the frozen executable (models, decoder, Hamlib, HamNoise)")
    exe = app / ("VU3INI MorseMate.exe" if IS_WIN else "VU3INI MorseMate")
    out = BUILD / "selftest.json"
    out.unlink(missing_ok=True)
    env = dict(os.environ, MORSEMATE_SELFTEST_OUT=str(out), MORSEMATE_HOME=str(BUILD / "selftest_home"),
               QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([str(exe), "--selftest"], env=env, timeout=300)
    report = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    print(json.dumps(report, indent=2))
    if r.returncode != 0:
        raise SystemExit("Frozen self-test failed - packaging aborted.")
    return report


def write_manifest(app: Path, version: str, flavor: str, py: Path, selftest: dict) -> Path:
    step("Writing offline dependency verification manifest")
    files = []
    for f in sorted(app.rglob("*")):
        if f.is_file():
            files.append({"path": f.relative_to(app).as_posix(), "size": f.stat().st_size, "sha256": sha256(f)})
    pkgs = subprocess.run([str(py), "-m", "pip", "list", "--format=json"], capture_output=True, text=True).stdout
    manifest = {
        "app": "VU3INI MorseMate", "version": version, "flavor": flavor,
        "built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "build_host": {"python": platform.python_version(), "os": platform.platform()},
        "components": {"hamlib": HAMLIB_VERSION, "deepcw_models": {n: sha256(ROOT / "models" / n)
                                                                   for n in MODEL_FILES[:-1]}},
        "python_packages": json.loads(pkgs or "[]"),
        "selftest": selftest,
        "file_count": len(files),
        "files": files,
        "verify": "Every file installed under the application folder must match the sha256 listed here.",
    }
    path = DIST / "manifest.json"
    path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return path


def find_iscc(explicit: str | None) -> Path:
    for c in ([explicit] if explicit else []) + ISCC_CANDIDATES:
        if c and Path(c).exists():
            return Path(c)
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    print("  Inno Setup not found - trying: winget install --id JRSoftware.InnoSetup -e")
    subprocess.run(["winget", "install", "--id", "JRSoftware.InnoSetup", "-e", "--silent",
                    "--accept-package-agreements", "--accept-source-agreements"], check=False)
    for c in ISCC_CANDIDATES:
        if Path(c).exists():
            return Path(c)
    raise SystemExit("Inno Setup 6 (ISCC.exe) not found. Install it from https://jrsoftware.org/isdl.php "
                     "or pass --iscc <path>.")


def compile_installer(iscc: Path, app: Path, version: str, flavor: str, with_cp210x: bool) -> Path:
    step("Compiling the Inno Setup GUI installer")
    out_dir = DIST / "installer"
    out_dir.mkdir(parents=True, exist_ok=True)
    defines = [f"/DAppVersion={version}", f"/DSourceDir={app}", f"/DOutputDir={out_dir}"]
    if flavor == "gpu" and (app / "_internal" / "nvidia").exists():
        defines.append("/DWithCuda")
    if with_cp210x:
        defines.append("/DWithCP210x")
    run([iscc, *defines, INSTALLER / "MorseMate.iss"])
    setup = out_dir / f"VU3INI_MorseMate_Setup_v{version}.exe"
    if not setup.exists():
        raise SystemExit("Installer was not produced")
    return setup


def package(version: str, setup: Path, manifest: Path) -> Path:
    step("Packaging the versioned release archive")
    sums = DIST / "SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(p)}  {p.name}\n" for p in (setup, manifest)), encoding="utf-8")
    readme = DIST / "README_INSTALL.txt"
    readme.write_text(textwrap.dedent(f"""\
        VU3INI MorseMate {version} - created by Sasanka Boruah (VU3INI)

        1. Verify the download:  certutil -hashfile {setup.name} SHA256  (compare with SHA256SUMS.txt)
        2. Run {setup.name} and follow the wizard. No internet connection is needed.
        3. manifest.json lists the SHA-256 of every installed file for offline verification.
        Contact: hamvu3ini@gmail.com
        """), encoding="utf-8")
    archive = DIST / f"VU3INI_MorseMate_v{version}.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in (setup, manifest, sums, readme):
            zf.write(p, p.name)
    print(f"\n  RELEASE READY: {archive}  ({archive.stat().st_size / 2**20:.1f} MB)")
    return archive


# --------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bump", choices=("patch", "minor", "major"), help="increment version.json before building")
    ap.add_argument("--bump-only", action="store_true", help="only bump the version, do not build")
    ap.add_argument("--flavor", choices=("gpu", "cpu"), default="gpu", help="gpu = CUDA-capable build (default)")
    ap.add_argument("--offline", action="store_true", help="use only vendor/wheels and files already in the tree")
    ap.add_argument("--iscc", help="path to ISCC.exe")
    ap.add_argument("--no-cp210x", action="store_true", help="do not bundle the CP210x driver option")
    ap.add_argument("--rebuild-hamnoise", action="store_true", help="recompile hamnoise.dll with zig cc")
    args = ap.parse_args(argv)

    if args.bump:
        print(f"Version bumped to {bump_version(args.bump)}")
        if args.bump_only:
            return 0
    if not IS_WIN:
        print("NOTE: the executable and GUI installer can only be produced on Windows. "
              "On this OS the script runs the vendoring checks and the test gate only.")
    stamp_build_date()
    version = read_version()["version"]
    py = venv_python()
    install_requirements(py, args.flavor, args.offline)
    vendor_models(args.offline)
    vendor_hamlib(args.offline)
    vendor_hamnoise(args.rebuild_hamnoise, py)
    with_cp210x = vendor_cp210x(args.offline, args.no_cp210x or not IS_WIN)
    make_artwork(py)
    write_version_resource(version)
    run_tests(py)
    if not IS_WIN:
        print("\nTest gate passed. Re-run on Windows to build the installer.")
        return 0
    app = pyinstaller(py)
    report = frozen_selftest(app)
    manifest = write_manifest(app, version, args.flavor, py, report)
    setup = compile_installer(find_iscc(args.iscc), app, version, args.flavor, with_cp210x)
    package(version, setup, manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
