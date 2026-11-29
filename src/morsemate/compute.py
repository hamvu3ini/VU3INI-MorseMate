"""Adaptive hardware compute manager: CPU / NVIDIA CUDA / Hybrid with OOM fallback."""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

MODES = ("Auto", "CPU Only", "NVIDIA GPU Only", "Hybrid CPU+GPU")
CUDA = "CUDAExecutionProvider"
CPU = "CPUExecutionProvider"

OOM_MARKERS = ("CUDA_ERROR_OUT_OF_MEMORY", "out of memory", "OUT_OF_MEMORY", "cudaErrorMemoryAllocation",
               "Failed to allocate memory", "BFCArena")
CUDA_FAILURE_MARKERS = OOM_MARKERS + ("CUDA failure", "CUDNN", "cudnn", "CUBLAS", "cublas",
                                      "LoadLibrary failed", "onnxruntime_providers_cuda")


def _ort():
    import onnxruntime as ort  # imported lazily so tests can monkeypatch
    return ort


@dataclass
class HardwareInfo:
    providers: list[str] = field(default_factory=list)
    cuda_available: bool = False
    gpu_name: str = ""
    vram_total_mb: int = 0
    vram_free_mb: int = 0
    ram_total_mb: int = 0
    ram_free_mb: int = 0
    cpu_count: int = 1

    def summary(self) -> str:
        gpu = f"{self.gpu_name} {self.vram_free_mb}/{self.vram_total_mb} MB free" if self.cuda_available else "none"
        return (f"CPU threads: {self.cpu_count} | RAM {self.ram_free_mb}/{self.ram_total_mb} MB free | "
                f"CUDA GPU: {gpu} | ORT providers: {', '.join(self.providers)}")


def _ram_mb() -> tuple[int, int]:
    try:
        if os.name == "nt":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))  # type: ignore[attr-defined]
            return st.ullTotalPhys // 2**20, st.ullAvailPhys // 2**20
        pages = os.sysconf("SC_PHYS_PAGES")
        avail = os.sysconf("SC_AVPHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        return pages * size // 2**20, avail * size // 2**20
    except (OSError, ValueError, AttributeError):
        return 0, 0


def _nvidia_smi(index: int = 0) -> tuple[str, int, int]:
    exe = shutil.which("nvidia-smi")
    if not exe and os.name == "nt":
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        exe = cand if os.path.exists(cand) else None
    if not exe:
        return "", 0, 0
    try:
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4, creationflags=flags).stdout
        rows = [r.split(",") for r in out.strip().splitlines() if r.strip()]
        if index < len(rows):
            name, total, free = (c.strip() for c in rows[index])
            return name, int(float(total)), int(float(free))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return "", 0, 0


def preload_cuda_dlls() -> None:
    """onnxruntime-gpu >= 1.21 can load CUDA/cuDNN from the bundled nvidia-* wheels."""
    base = getattr(sys, "_MEIPASS", None)
    if base and os.name == "nt":
        # frozen build: CUDA/cuDNN DLLs live in _internal/nvidia/<pkg>/bin
        nv = os.path.join(base, "nvidia")
        if os.path.isdir(nv):
            for pkg in os.listdir(nv):
                bindir = os.path.join(nv, pkg, "bin")
                if os.path.isdir(bindir):
                    try:
                        os.add_dll_directory(bindir)
                    except OSError:
                        pass
                    os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")
    try:
        ort = _ort()
        if hasattr(ort, "preload_dlls"):
            ort.preload_dlls()
    except Exception as exc:  # noqa: BLE001 - optional
        log.debug("preload_dlls skipped: %s", exc)


def detect_hardware(cuda_index: int = 0) -> HardwareInfo:
    info = HardwareInfo(cpu_count=os.cpu_count() or 1)
    info.ram_total_mb, info.ram_free_mb = _ram_mb()
    try:
        info.providers = list(_ort().get_available_providers())
    except Exception:  # noqa: BLE001
        info.providers = [CPU]
    if CUDA in info.providers:
        name, total, free = _nvidia_smi(cuda_index)
        info.gpu_name = name or "NVIDIA GPU"
        info.vram_total_mb, info.vram_free_mb = total, free
        info.cuda_available = True
    return info


def is_oom_error(exc: BaseException) -> bool:
    msg = f"{type(exc).__name__}: {exc}"
    return any(m.lower() in msg.lower() for m in OOM_MARKERS)


def is_cuda_error(exc: BaseException) -> bool:
    msg = f"{type(exc).__name__}: {exc}"
    return any(m.lower() in msg.lower() for m in CUDA_FAILURE_MARKERS)


SessionFactory = Callable[[str, list, object], object]


def default_session_factory(model_path: str, providers: list, sess_options: object) -> object:
    return _ort().InferenceSession(model_path, sess_options=sess_options, providers=providers)


class GuardedSession:
    """ONNX Runtime session that transparently falls back to CPU on CUDA OOM / failure.

    ``run(feed)`` never raises a CUDA error when ``auto_fallback`` is on: the GPU
    session is torn down, a CPU session is built and the same input is re-run,
    so no audio is lost.
    """

    def __init__(self, model_path: str, want_gpu: bool, cuda_index: int = 0, cpu_threads: int = 0,
                 auto_fallback: bool = True, on_banner: Callable[[str], None] | None = None,
                 factory: SessionFactory | None = None, name: str = "model") -> None:
        self.model_path = str(model_path)
        self.cuda_index = cuda_index
        self.cpu_threads = cpu_threads
        self.auto_fallback = auto_fallback
        self.on_banner = on_banner or (lambda m: None)
        self.factory = factory or default_session_factory
        self.name = name
        self._lock = threading.Lock()
        self.session = None
        self.device = "CPU"
        self.fallback_count = 0
        self._build(want_gpu)

    # -- construction
    def _options(self):
        try:
            opts = _ort().SessionOptions()
            if self.cpu_threads > 0:
                opts.intra_op_num_threads = self.cpu_threads
                opts.inter_op_num_threads = 1
            opts.log_severity_level = 3
            return opts
        except Exception:  # noqa: BLE001
            return None

    def _build(self, want_gpu: bool) -> None:
        if want_gpu:
            providers = [(CUDA, {"device_id": self.cuda_index, "arena_extend_strategy": "kSameAsRequested",
                                 "cudnn_conv_algo_search": "HEURISTIC"}), CPU]
            try:
                sess = self.factory(self.model_path, providers, self._options())
                active = sess.get_providers() if hasattr(sess, "get_providers") else [CUDA]
                if CUDA in active:
                    self.session, self.device = sess, "NVIDIA CUDA"
                    return
                self.session, self.device = sess, "CPU"
                self.on_banner(f"{self.name}: CUDA provider unavailable - running on CPU.")
                return
            except Exception as exc:  # noqa: BLE001
                if not self.auto_fallback:
                    raise
                self.fallback_count += 1
                kind = "GPU out of memory" if is_oom_error(exc) else "GPU initialisation failed"
                log.warning("%s for %s: %s", kind, self.name, exc)
                self.on_banner(f"{kind} while loading {self.name} - switched to CPU automatically.")
        self.session = self.factory(self.model_path, [CPU], self._options())
        self.device = "CPU"

    def fall_back_to_cpu(self, reason: str) -> None:
        with self._lock:
            self.session = None  # release GPU memory
            self.session = self.factory(self.model_path, [CPU], self._options())
            self.device = "CPU"
            self.fallback_count += 1
        self.on_banner(f"{reason} during {self.name} inference - switched to CPU automatically.")

    # -- inference
    def run(self, output_names, feed: dict) -> list:
        try:
            with self._lock:
                return self.session.run(output_names, feed)
        except Exception as exc:  # noqa: BLE001
            if self.device != "CPU" and self.auto_fallback and (is_oom_error(exc) or is_cuda_error(exc)):
                self.fall_back_to_cpu("GPU out of memory" if is_oom_error(exc) else "GPU error")
                with self._lock:
                    return self.session.run(output_names, feed)
            raise

    def runner(self, input_name: str, output_name: str) -> Callable[[np.ndarray], np.ndarray]:
        def _run(spec: np.ndarray) -> np.ndarray:
            return self.run([output_name], {input_name: spec})[0]
        return _run


@dataclass
class ComputePlan:
    primary_gpu: bool
    secondary_gpu: bool
    label: str


class ComputeManager:
    def __init__(self, mode: str = "Auto", cuda_index: int = 0, cpu_threads: int = 0,
                 auto_fallback: bool = True, hardware: HardwareInfo | None = None) -> None:
        self.mode = mode if mode in MODES else "Auto"
        self.cuda_index = cuda_index
        self.cpu_threads = cpu_threads
        self.auto_fallback = auto_fallback
        if hardware is None:
            preload_cuda_dlls()
            hardware = detect_hardware(cuda_index)
        self.hw = hardware

    def plan(self, multichannel: bool = False) -> ComputePlan:
        gpu = self.hw.cuda_available
        if self.mode == "CPU Only" or not gpu:
            label = "CPU" if self.mode != "NVIDIA GPU Only" or not gpu else "CPU"
            return ComputePlan(False, False, label)
        if self.mode == "NVIDIA GPU Only":
            return ComputePlan(True, True, "NVIDIA CUDA")
        if self.mode == "Hybrid CPU+GPU" or (self.mode == "Auto" and multichannel):
            return ComputePlan(True, False, "Hybrid")
        return ComputePlan(True, True, "NVIDIA CUDA")

    def session(self, model_path, gpu: bool, on_banner=None, name: str = "model",
                factory: SessionFactory | None = None) -> GuardedSession:
        return GuardedSession(str(model_path), gpu, self.cuda_index, self.cpu_threads, self.auto_fallback,
                              on_banner, factory, name)


def running_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
