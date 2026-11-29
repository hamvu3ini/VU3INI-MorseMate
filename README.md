# VU3INI MorseMate

Offline CW (Morse) decoder, keyer, waterfall and ADIF logger for the **Icom IC-7300 / IC-7300MK2** and
**Yaesu FTDX10 / FT-710** over a single USB cable. Created by **Sasanka Boruah (VU3INI)** — hamvu3ini@gmail.com.

## Features

- **DeepCW neural decoding** (e04/deepcw-engine): exact port of the reference STFT + `noise_q90_log1p` +
  stitched-window CTC pipeline, streaming with dimmed tentative and solid confirmed text, WPM, SNR and confidence.
  Standard (400–1200 Hz) and Narrow/Fast models, optional CTC prefix beam search, Goertzel DSP fallback.
- **HamNoise neural noise reduction** (e04/HamNoise CW GRU model compiled into `hamnoise.dll`) with spectral fallback.
- **Rig control**: native pyserial CI-V (IC-7300 0x94, IC-7300MK2 0xB6) and Yaesu CAT, or bundled **Hamlib 4.7.2
  rigctld**. Native text keying (CI-V `0x17`, Yaesu `KM`+`KY`, rigctld `b`), DTR/RTS keying on the second COM port,
  VFO A/B, CW/CW-R, FIL1–3, keyer WPM, BK-IN, pitch, instant **ESC** abort, 12 macros, live type-ahead.
- **Compute manager**: Auto / CPU / NVIDIA GPU / Hybrid (primary model on GPU, skimmer channels on CPU) with
  automatic CUDA out-of-memory fallback to CPU without losing audio.
- Timestamps in the RX and TX windows in any time zone (e.g. Asia/Kolkata, UTC+05:30) and format; ADIF stays UTC.
- Editable F1–F12 macros (Settings > Macros, or right-click a macro button) with tag buttons, live preview,
  import/export.
- (i) help icons next to every control and setting: hover to read, move away to close.
- One-click updates from GitHub (hamvu3ini/VU3INI-MorseMate), daily check at start-up, skip-version, offline lock.
- 4"×3" Terms-of-Use splash gate, Dark/Light themes, searchable offline Help (F1), full Settings, About.

## Project layout

```
src/morsemate/          application package
  deepcw.py             DeepCW preprocessing, stitcher, CTC greedy/beam, streaming decoder
  dsp.py, dspdecoder.py resampler, Hilbert shifter, filters, waterfall, WPM, Goertzel decoder
  denoise.py            HamNoise ctypes wrapper + spectral denoiser
  compute.py            hardware detection, GuardedSession (OOM fallback), compute plans
  engine.py             audio -> DSP -> decoder(s) engine (no Qt; unit tested)
  rig/                  icom.py, yaesu.py, hamlib.py, serialkey.py, ports.py, factory.py
  ui/                   splash, main window, waterfall, settings, help, about, theme, logo
assets/                 VU3INI logo, icon, help/help.md
models/                 DeepCW ONNX models + metadata (MIT)
bin/hamlib/             Hamlib 4.7.2 Windows x64 binaries (LGPL/GPL)
bin/hamnoise/           hamnoise.dll (Windows) / libhamnoise.so (Linux tests)
third_party/hamnoise/   HamNoise C sources + shim used to build the DLL
installer/              Inno Setup script, wizard artwork, licence texts
tests/                  pytest suite (the release gate)
build_release.py        one-command release builder
```

## One-click (Windows 10/11)

- **Run_MorseMate.bat** - double-click. The first run installs Python 3.12 if needed, sets up a private `.venv`
  (GPU packages when an NVIDIA card is found, CPU otherwise) and starts MorseMate; later runs start it at once.
  `Run_MorseMate.bat debug` keeps a console open to show errors; `cpu` forces CPU packages; `reset` starts setup over.
- **Update_MorseMate.bat** - updates a source copy from GitHub (`yes` = without asking). Installed copies use the
  **Updates** button in the program, which downloads the release installer, verifies it and upgrades silently.
- **Build_Installer.bat** - builds `dist\VU3INI_MorseMate_v<ver>.zip` with the Setup wizard.
  Add `cpu` for a smaller CPU-only installer, or `patch` / `minor` / `major` to bump the version first.

- **Publish_to_GitHub.bat** - commits the source, creates/pushes the public `VU3INI-MorseMate` repository with the
  signed-in GitHub CLI, and attaches `dist\VU3INI_MorseMate_v<ver>.zip` as the GitHub Release (offers to build it).

## Run from source manually (Windows 10/11)

```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt          (or requirements-gpu.txt for NVIDIA CUDA)
set PYTHONPATH=src
python -m morsemate
```

## Publishing an update (for the author)

1. Make the changes, then `py -3.12 build_release.py --bump minor` (or `patch`) - this raises version.json,
   runs the tests and builds `dist\VU3INI_MorseMate_v<ver>.zip`.
2. Push the source to GitHub (`git add -A`, `git commit`, `git push`). Source copies can update from `main` now.
3. Create a GitHub Release tagged `v<ver>` and attach `dist\VU3INI_MorseMate_v<ver>.zip` (exactly that name):
   `gh release create v<ver> dist\VU3INI_MorseMate_v<ver>.zip --title "VU3INI MorseMate v<ver>" --notes "..."`.
   Installed copies find it with the Updates button. The release notes are shown in the update window.

## Build the installer

On Windows with Python 3.11–3.13 and internet for the first run (Inno Setup 6 is installed via winget if missing):

```
py -3.12 build_release.py                  # GPU build  -> dist\VU3INI_MorseMate_v1.0.0.zip
py -3.12 build_release.py --flavor cpu     # CPU-only, much smaller
py -3.12 build_release.py --bump patch     # 1.0.0 -> 1.0.1 then build
py -3.12 build_release.py --offline        # rebuild using vendor\wheels only
```

The build stops if any test fails. The zip contains `VU3INI_MorseMate_Setup_v<ver>.exe`, `manifest.json`
(SHA-256 of every installed file), `SHA256SUMS.txt` and `README_INSTALL.txt`.

## Tests

```
pip install -r requirements.txt -r requirements-build.txt
set QT_QPA_PLATFORM=offscreen
python -m pytest tests -q
```

See `THIRD_PARTY_NOTICES.md` for licences and credits.
