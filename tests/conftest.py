import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["MORSEMATE_HOME"] = tempfile.mkdtemp(prefix="morsemate_test_")
os.environ["MORSEMATE_NO_UPDATE_CHECK"] = "1"

import numpy as np  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(scope="session")
def cpu_runner():
    """Factory: model filename -> (meta, run) on CPUExecutionProvider."""
    import onnxruntime as ort

    from morsemate.deepcw import load_model_info
    from morsemate.paths import models_dir

    cache = {}

    def make(name: str = "model.onnx"):
        if name not in cache:
            info = load_model_info(models_dir() / name)
            sess = ort.InferenceSession(str(info.path), providers=["CPUExecutionProvider"])
            meta = info.meta

            def run(spec, s=sess, m=meta):
                return s.run([m["onnx_output_name"]], {m["onnx_input_name"]: spec})[0]
            cache[name] = (info, run)
        return cache[name]
    return make


class MockSerial:
    """In-memory serial port. ``responder(bytes_written) -> bytes_to_return``."""

    def __init__(self, responder=None):
        self.responder = responder or (lambda data: b"")
        self.written: list[bytes] = []
        self.rx = bytearray()
        self.dtr = False
        self.rts = False
        self.closed = False

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        self.rx.extend(self.responder(bytes(data)))
        return len(data)

    def read(self, size: int = 1) -> bytes:
        out = bytes(self.rx[:size])
        del self.rx[:size]
        return out

    def reset_input_buffer(self) -> None:
        self.rx.clear()

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def mock_serial():
    return MockSerial


def cer(ref: str, hyp: str) -> float:
    """Character error rate (Levenshtein / len(ref))."""
    ref, hyp = ref.strip(), hyp.strip()
    d = np.arange(len(hyp) + 1)
    for i, rc in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, hc in enumerate(hyp, 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (rc != hc))
            prev, d[j] = d[j], cur
    return d[len(hyp)] / max(1, len(ref))
