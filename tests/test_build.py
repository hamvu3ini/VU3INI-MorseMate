"""Release tooling: version bump helper, installer script and bundled-asset sanity checks."""
import json
import re

import pytest

import build_release
from morsemate.paths import app_root


@pytest.fixture
def temp_version(tmp_path, monkeypatch):
    f = tmp_path / "version.json"
    f.write_text(json.dumps({"name": "VU3INI MorseMate", "version": "1.0.0", "build_date": "2026-11-28"}))
    monkeypatch.setattr(build_release, "VERSION_FILE", f)
    return f


@pytest.mark.parametrize("part,expected", [("patch", "1.0.1"), ("minor", "1.1.0"), ("major", "2.0.0")])
def test_version_bump(temp_version, part, expected):
    assert build_release.bump_version(part, "2026-12-01") == expected
    data = json.loads(temp_version.read_text())
    assert data["version"] == expected and data["build_date"] == "2026-12-01"


def test_version_bump_sequence(temp_version):
    build_release.bump_version("patch")
    build_release.bump_version("patch")
    assert build_release.bump_version("minor") == "1.1.0"
    with pytest.raises(ValueError):
        build_release.bump_version("huge")


def test_bump_only_cli(temp_version):
    assert build_release.main(["--bump", "patch", "--bump-only"]) == 0
    assert json.loads(temp_version.read_text())["version"] == "1.0.1"


def test_central_version_file_is_semver():
    data = json.loads((app_root() / "version.json").read_text())
    assert re.fullmatch(r"\d+\.\d+\.\d+", data["version"])


def test_inno_setup_script_requirements():
    iss = (app_root() / "installer" / "MorseMate.iss").read_text(encoding="utf-8")
    assert "OutputBaseFilename=VU3INI_MorseMate_Setup_v{#AppVersion}" in iss
    assert "WizardSmallImageFile=wizard_small.bmp" in iss and "WizardImageFile=wizard_large.bmp" in iss
    assert "desktopicon" in iss and "{autodesktop}" in iss and "{group}" in iss and "{uninstallexe}" in iss
    assert "pnputil.exe" in iss and "cp210x" in iss
    for status in ("offline Python runtime", "DeepCW neural ONNX models", "Hamlib 4.7.2"):
        assert status in iss
    assert "WizardForm.StatusLabel.Caption" in iss


def test_installer_texts_generated(tmp_path, monkeypatch):
    monkeypatch.setattr(build_release, "INSTALLER", tmp_path)
    build_release.write_installer_texts()
    terms = (tmp_path / "license_terms.txt").read_text(encoding="utf-8")
    assert "By clicking 'Agree & Continue' (or 'OK')" in terms and "<" not in terms
    assert "Hamlib" in (tmp_path / "credits.txt").read_text(encoding="utf-8")


def test_offline_assets_present():
    root = app_root()
    for rel in ("models/model.onnx", "models/model.onnx.json", "models/model_narrow.onnx",
                "models/model_narrow.onnx.json", "bin/hamlib/rigctld.exe", "bin/hamlib/libhamlib-4.dll",
                "bin/hamnoise/hamnoise.dll", "assets/vu3ini_logo.png", "assets/morsemate.ico",
                "assets/help/help.md", "MorseMate.spec", "THIRD_PARTY_NOTICES.md"):
        assert (root / rel).exists(), rel
