"""Hardware compute manager & CUDA OOM fallback tests (GPU simulated)."""
import pytest

from conftest import cer
from morsemate import compute, morse
from morsemate.audio import write_wav
from morsemate.compute import CPU, CUDA, ComputeManager, GuardedSession, HardwareInfo
from morsemate.paths import models_dir

OOM_MSG = ("[ONNXRuntimeError] : 6 : RUNTIME_EXCEPTION : CUDA failure 2: out of memory ; "
           "GPU=0 ; CUDA_ERROR_OUT_OF_MEMORY")


class OrtException(RuntimeError):
    """Stand-in for onnxruntime's capi Fail/RuntimeException."""


def real_cpu(path, opts=None):
    import onnxruntime as ort
    return ort.InferenceSession(path, sess_options=opts, providers=[CPU])


class FakeGpuSession:
    """Behaves like a CUDA session; raises OOM on run after ``ok_runs`` successful runs."""

    def __init__(self, path, ok_runs, opts=None):
        self.inner = real_cpu(path, opts)
        self.ok_runs = ok_runs
        self.runs = 0
        self.released = False

    def get_providers(self):
        return [CUDA, CPU]

    def run(self, names, feed):
        self.runs += 1
        if self.runs > self.ok_runs:
            raise OrtException(OOM_MSG)
        return self.inner.run(names, feed)


def factory_oom_on_init(log):
    def f(path, providers, opts):
        names = [p[0] if isinstance(p, tuple) else p for p in providers]
        log.append(names)
        if CUDA in names:
            raise OrtException(OOM_MSG)
        return real_cpu(path, opts)
    return f


def factory_oom_on_run(log, ok_runs=2):
    def f(path, providers, opts):
        names = [p[0] if isinstance(p, tuple) else p for p in providers]
        log.append(names)
        if CUDA in names:
            return FakeGpuSession(path, ok_runs, opts)
        return real_cpu(path, opts)
    return f


def gpu_hw():
    return HardwareInfo(providers=[CUDA, CPU], cuda_available=True, gpu_name="NVIDIA GeForce RTX 5060",
                        vram_total_mb=8151, vram_free_mb=7000, ram_total_mb=32000, ram_free_mb=20000, cpu_count=12)


def test_oom_detection():
    assert compute.is_oom_error(OrtException(OOM_MSG))
    assert compute.is_oom_error(RuntimeError("cudaErrorMemoryAllocation"))
    assert not compute.is_oom_error(ValueError("bad input shape"))
    assert compute.is_cuda_error(RuntimeError("CUDNN_STATUS_EXECUTION_FAILED"))


def test_oom_during_session_initialisation_falls_back_to_cpu():
    log, banners = [], []
    s = GuardedSession(str(models_dir() / "model.onnx"), True, on_banner=banners.append,
                       factory=factory_oom_on_init(log), name="primary decoder")
    assert s.device == "CPU"
    assert log == [[CUDA, CPU], [CPU]]
    assert banners and "out of memory" in banners[0].lower()
    assert s.fallback_count == 1


def test_oom_during_inference_falls_back_without_losing_the_frame():
    import numpy as np
    log, banners = [], []
    s = GuardedSession(str(models_dir() / "model_narrow.onnx"), True, on_banner=banners.append,
                       factory=factory_oom_on_run(log, ok_runs=1))
    assert s.device == "NVIDIA CUDA"
    spec = np.random.default_rng(0).random((1, 1, 200, 3), dtype=np.float32)
    first = s.run(["log_probs"], {"spectrogram": spec})[0]
    second = s.run(["log_probs"], {"spectrogram": spec})[0]    # GPU raises OOM here -> CPU re-run
    assert s.device == "CPU"
    assert np.allclose(first, second, atol=1e-4)
    assert banners and "switched to cpu" in banners[-1].lower()


def test_without_auto_fallback_errors_propagate():
    with pytest.raises(OrtException):
        GuardedSession(str(models_dir() / "model.onnx"), True, auto_fallback=False, factory=factory_oom_on_init([]))


def test_non_cuda_errors_are_not_swallowed():
    import numpy as np
    s = GuardedSession(str(models_dir() / "model.onnx"), False, factory=lambda p, pr, o: real_cpu(p, o))
    with pytest.raises(Exception):
        s.run(["log_probs"], {"wrong_name": np.zeros((1, 1, 10, 65), np.float32)})


def test_compute_plans():
    hw = gpu_hw()
    assert ComputeManager("Auto", hardware=hw).plan().label == "NVIDIA CUDA"
    assert ComputeManager("Auto", hardware=hw).plan(multichannel=True).label == "Hybrid"
    hyb = ComputeManager("Hybrid CPU+GPU", hardware=hw).plan()
    assert hyb.primary_gpu and not hyb.secondary_gpu and hyb.label == "Hybrid"
    assert ComputeManager("CPU Only", hardware=hw).plan().label == "CPU"
    assert ComputeManager("NVIDIA GPU Only", hardware=hw).plan().primary_gpu
    nogpu = HardwareInfo(providers=[CPU])
    assert ComputeManager("NVIDIA GPU Only", hardware=nogpu).plan().label == "CPU"
    assert ComputeManager("bogus", hardware=nogpu).mode == "Auto"


def test_detect_hardware_reports_cpu_and_ram():
    info = compute.detect_hardware()
    assert CPU in info.providers
    assert info.cpu_count >= 1
    assert info.ram_total_mb > 0
    assert "CPU threads" in info.summary()


def test_engine_keeps_decoding_through_gpu_oom(tmp_path):
    """Hybrid mode: primary 'GPU' session hits OOM mid-stream; engine falls back and text is intact."""
    import time

    from morsemate import audio, engine
    text = "CQ CQ DE VU3INI VU3INI K"
    sig = morse.synthesize(text, 25, 700, 48000, snr_db=3, seed=2)
    wav = tmp_path / "t.wav"
    write_wav(wav, 48000, sig * 0.5)
    log, banners, out, devices, done = [], [], [], [], []
    cb = engine.Callbacks(on_text=lambda u: out.append(u.committed), on_banner=banners.append,
                          on_device=devices.append, on_finished=lambda: done.append(1))
    cm = ComputeManager("Hybrid CPU+GPU", hardware=gpu_hw())
    eng = engine.DecodeEngine(engine.EngineConfig(model="Standard model.onnx", marker_hz=700, bandwidth_hz=250,
                                                  skimmer_channels=1),
                              cm, cb, session_factory=factory_oom_on_run(log, ok_runs=3))
    assert eng.device_label == "Hybrid"
    eng.start(audio.FileInput(wav, realtime=False))
    t0 = time.time()
    while not done and time.time() - t0 < 60:
        time.sleep(0.05)
    eng.stop()
    assert done, "engine did not finish"
    assert any("switched to cpu" in b.lower() for b in banners)
    assert devices[-1] == "CPU"
    assert cer(text, "".join(out)) <= 0.05, "".join(out)
