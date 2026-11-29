# Third-party notices - VU3INI MorseMate

VU3INI MorseMate (c) 2026 Sasanka Boruah (VU3INI). The following open-source components are bundled.
Each remains under its own licence; full licence texts are installed next to the component.

| Component | Author(s) | Licence | Bundled as |
|---|---|---|---|
| deepcw-engine / DeepCW models (model.onnx, model_narrow.onnx + metadata) | e04 | MIT (LICENSE file in repository) | `_internal/models/` |
| HamNoise CW denoiser (C core compiled to hamnoise.dll, unmodified algorithm, thin C ABI shim) | e04 | MIT | `_internal/bin/hamnoise/` |
| Hamlib 4.7.2 (rigctld.exe, rigctl.exe, libhamlib-4.dll, unmodified official Windows build) | Frank Singleton, Stéphane Fillod, Nate Bargmann N0NB, Mike Black W9MDB, George Baltz N3GB and contributors | LGPL-2.1+ (library) / GPL-2.0+ (utilities) | `_internal/bin/hamlib/` |
| ONNX Runtime | Microsoft | MIT | `_internal/onnxruntime/` |
| NVIDIA CUDA / cuDNN runtime (GPU build only, via nvidia-* wheels) | NVIDIA | NVIDIA EULA (redistributable) | `_internal/nvidia/` |
| Python | Python Software Foundation | PSF-2.0 | `_internal/` |
| PySide6 / Qt 6 | The Qt Company | LGPL-3.0 (dynamically linked, replaceable) | `_internal/PySide6/` |
| NumPy | NumPy developers | BSD-3-Clause | `_internal/numpy/` |
| python-sounddevice / PortAudio | Matthias Geier / Ross Bencina, Phil Burk et al. | MIT | `_internal/_sounddevice_data/` |
| pySerial | Chris Liechti | BSD-3-Clause | `_internal/serial/` |
| tzdata (IANA time-zone database for Python) | Python Software Foundation / IANA | Apache-2.0 / public domain | `_internal/tzdata/` |
| PyInstaller bootloader | PyInstaller team | GPL-2.0 with bootloader exception | `VU3INI MorseMate.exe` |
| Inno Setup | Jordan Russell, Martijn Laan | Inno Setup licence | setup program |
| Silicon Labs CP210x VCP driver (optional) | Silicon Laboratories | Silicon Labs licence | `drivers/cp210x/` |

Notes

* The upstream deepcw-engine README states AGPL-3.0-only while its LICENSE file (checked 2026-11-28) is MIT.
  MorseMate relies on the MIT LICENSE file; please re-check upstream before redistributing commercially.
* Hamlib sources: https://github.com/Hamlib/Hamlib (tag 4.7.2). The bundled binaries are the official
  `hamlib-w64-4.7.2.zip` release assets, unmodified.
* HamNoise sources (and the shim used to build `hamnoise.dll`) are included in `third_party/hamnoise/` of the
  MorseMate source tree.
