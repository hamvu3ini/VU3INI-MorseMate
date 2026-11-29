"""Decode engine: audio source -> DSP chain -> DeepCW / Goertzel (+ skimmer channels).

Pure Python (no Qt) so it can be unit tested; the UI receives results through
callbacks invoked from the engine thread.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import dsp
from .compute import ComputeManager, GuardedSession
from .deepcw import DecodeUpdate, StreamingDeepCW, load_model_info
from .denoise import make_denoiser
from .dspdecoder import GoertzelDecoder
from .paths import find_model

log = logging.getLogger(__name__)


@dataclass
class EngineConfig:
    model: str = "Standard model.onnx"
    marker_hz: float = 600.0
    bandwidth_hz: float = 250.0
    nr_enabled: bool = False
    nr_level: float = 0.7
    nr_to_decoder: bool = False
    beam_width: int = 0
    confidence_threshold: float = 0.0
    skimmer_channels: int = 0
    wabun: bool = False
    initial_wpm: float = 20.0


@dataclass
class Callbacks:
    on_text: Callable[[DecodeUpdate], None] = lambda u: None
    on_waterfall: Callable[[np.ndarray], None] = lambda row: None
    on_wpm: Callable[[float], None] = lambda w: None
    on_level: Callable[[float], None] = lambda db: None
    on_banner: Callable[[str], None] = lambda m: None
    on_skimmer: Callable[[float, str], None] = lambda hz, text: None
    on_monitor: Callable[[np.ndarray], None] | None = None
    on_record: Callable[[np.ndarray, int], None] | None = None
    on_device: Callable[[str], None] = lambda label: None
    on_finished: Callable[[], None] = lambda: None


def model_file_for(choice: str) -> str | None:
    if choice.startswith("Narrow"):
        return "model_narrow.onnx"
    if choice.startswith("Standard"):
        return "model.onnx"
    return None


class Decoder:
    """Wraps either a DeepCW streaming decoder or the Goertzel fallback on one channel."""

    def __init__(self, cfg: EngineConfig, session: GuardedSession | None, model_choice: str,
                 marker_hz: float) -> None:
        fname = model_file_for(model_choice)
        if fname and session is not None:
            self.info = load_model_info(find_model(fname))
            target = self.info.centre_hz
            meta = self.info.meta
            self.impl = StreamingDeepCW(meta, session.runner(meta["onnx_input_name"], meta["onnx_output_name"]),
                                        beam_width=cfg.beam_width, confidence_threshold=cfg.confidence_threshold)
            self.kind = "deepcw-narrow" if self.info.is_narrow else "deepcw"
        else:
            target = 800.0
            self.impl = GoertzelDecoder(dsp.MODEL_RATE, target, initial_wpm=cfg.initial_wpm, wabun=cfg.wabun)
            self.kind = "goertzel"
        self.channel = dsp.DecodeChannel(dsp.ChannelConfig(marker_hz, target, cfg.bandwidth_hz))
        self.history = np.zeros(0, np.float32)

    def retune(self, marker_hz: float, bandwidth_hz: float) -> None:
        c = self.channel.cfg
        self.channel.configure(dsp.ChannelConfig(marker_hz, c.target_hz, bandwidth_hz))

    def push(self, x9600: np.ndarray) -> list[DecodeUpdate]:
        y = self.channel.process(x9600)
        self.history = np.concatenate([self.history, y])[-8 * dsp.MODEL_RATE:]
        return self.impl.push(y)

    def flush(self) -> DecodeUpdate:
        return self.impl.flush()


@dataclass
class SkimChannel:
    hz: float
    decoder: Decoder
    text: str = ""
    last_seen: float = field(default_factory=time.monotonic)


class DecodeEngine:
    def __init__(self, cfg: EngineConfig, compute: ComputeManager, callbacks: Callbacks,
                 session_factory=None) -> None:
        self.cfg = cfg
        self.compute = compute
        self.cb = callbacks
        self.session_factory = session_factory
        self.source = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.waterfall = dsp.WaterfallAnalyzer()
        self.denoiser = None
        self.primary: Decoder | None = None
        self.primary_session: GuardedSession | None = None
        self.skim_session: GuardedSession | None = None
        self.skimmers: dict[float, SkimChannel] = {}
        self.device_label = "CPU"
        self._last_wpm = 0.0
        self._build()

    # ------------------------------------------------------------------ setup
    def _session(self, fname: str, gpu: bool, name: str) -> GuardedSession:
        return self.compute.session(find_model(fname), gpu, self._banner, name, self.session_factory)

    def _banner(self, msg: str) -> None:
        self.cb.on_banner(msg)
        self._update_device_label()

    def _update_device_label(self) -> None:
        devs = []
        if self.primary_session:
            devs.append(self.primary_session.device)
        if self.skim_session:
            devs.append(self.skim_session.device)
        if "NVIDIA CUDA" in devs and "CPU" in devs and self.skim_session is not None:
            label = "Hybrid"
        elif "NVIDIA CUDA" in devs:
            label = "NVIDIA CUDA"
        else:
            label = "CPU"
        self.device_label = label
        self.cb.on_device(label)

    def _build(self) -> None:
        cfg = self.cfg
        multichannel = cfg.skimmer_channels > 0
        plan = self.compute.plan(multichannel)
        fname = model_file_for(cfg.model)
        self.primary_session = self._session(fname, plan.primary_gpu, "primary decoder") if fname else None
        self.primary = Decoder(cfg, self.primary_session, cfg.model, cfg.marker_hz)
        self.skim_session = None
        if multichannel:
            self.skim_session = self._session("model_narrow.onnx", plan.secondary_gpu, "skimmer")
        self.denoiser = make_denoiser(cfg.nr_level) if cfg.nr_enabled else None
        self._update_device_label()

    def reconfigure(self, cfg: EngineConfig) -> None:
        with self._lock:
            rebuild = (cfg.model != self.cfg.model or cfg.skimmer_channels != self.cfg.skimmer_channels
                       or cfg.beam_width != self.cfg.beam_width
                       or cfg.confidence_threshold != self.cfg.confidence_threshold or cfg.wabun != self.cfg.wabun)
            nr_change = (cfg.nr_enabled, cfg.nr_level) != (self.cfg.nr_enabled, self.cfg.nr_level)
            self.cfg = cfg
            if rebuild:
                self.skimmers.clear()
                self._build()
            else:
                self.primary.retune(cfg.marker_hz, cfg.bandwidth_hz)
                if nr_change:
                    self.denoiser = make_denoiser(cfg.nr_level) if cfg.nr_enabled else None

    def retune(self, marker_hz: float, bandwidth_hz: float | None = None) -> None:
        with self._lock:
            self.cfg.marker_hz = marker_hz
            if bandwidth_hz:
                self.cfg.bandwidth_hz = bandwidth_hz
            self.primary.retune(self.cfg.marker_hz, self.cfg.bandwidth_hz)

    def autotune(self) -> float:
        hz = self.waterfall.peak_near(self.cfg.marker_hz, max(150.0, self.cfg.bandwidth_hz))
        self.retune(hz)
        return hz

    # ------------------------------------------------------------------ run
    def start(self, source) -> None:
        self.stop()
        self.source = source
        self.conditioner = dsp.InputConditioner(source.sample_rate)
        self._stop.clear()
        source.start()
        self._thread = threading.Thread(target=self._loop, name="decode-engine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(3)
        self._thread = None
        if self.source:
            self.source.stop()
            self.source = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def process_block(self, block: np.ndarray) -> None:
        """One audio block at the source rate (public for tests / file decode)."""
        x = self.conditioner.process(block)
        if len(x) == 0:
            return
        if self.cb.on_record:
            self.cb.on_record(block, self.source.sample_rate if self.source else 0)
        for row in self.waterfall.process(x):
            self.cb.on_waterfall(row)
        self.cb.on_level(dsp.rms_db(x))
        with self._lock:
            dec_in = x
            if self.denoiser is not None:
                clean = self.denoiser.process(x)
                if self.cb.on_monitor and len(clean):
                    self.cb.on_monitor(clean)
                if self.cfg.nr_to_decoder:
                    dec_in = clean
            for upd in self.primary.push(dec_in):
                self.cb.on_text(upd)
            if self.cfg.skimmer_channels > 0 and self.skim_session is not None:
                self._run_skimmers(x)

    def _wpm_tick(self) -> None:
        h = self.primary.history
        if len(h) >= 3 * dsp.MODEL_RATE:
            target = self.primary.channel.cfg.target_hz
            w = dsp.estimate_wpm(h, dsp.MODEL_RATE, target)
            if w:
                self._last_wpm = w if not self._last_wpm else 0.6 * self._last_wpm + 0.4 * w
                self.cb.on_wpm(self._last_wpm)

    def _run_skimmers(self, x: np.ndarray) -> None:
        now = time.monotonic()
        peaks = self.waterfall.strongest_peaks(self.cfg.skimmer_channels + 1, 80.0, 10.0)
        peaks = [p for p in peaks if abs(p - self.cfg.marker_hz) > 60][: self.cfg.skimmer_channels]
        for p in peaks:
            match = next((k for k in self.skimmers if abs(k - p) < 25), None)
            if match is None and len(self.skimmers) < self.cfg.skimmer_channels:
                d = Decoder(EngineConfig(model="Narrow/Fast model_narrow.onnx", bandwidth_hz=100),
                            self.skim_session, "Narrow/Fast model_narrow.onnx", p)
                self.skimmers[p] = SkimChannel(p, d)
            elif match is not None:
                self.skimmers[match].last_seen = now
        for hz, ch in list(self.skimmers.items()):
            if now - ch.last_seen > 20:
                del self.skimmers[hz]
                continue
            for upd in ch.decoder.push(x):
                if upd.committed:
                    ch.text = (ch.text + upd.committed)[-80:]
                    self.cb.on_skimmer(hz, ch.text)

    def _loop(self) -> None:
        last_wpm = time.monotonic()
        try:
            while not self._stop.is_set():
                block = self.source.read(0.2) if self.source else None
                if block is None:
                    if getattr(self.source, "finished", False):
                        with self._lock:
                            self.cb.on_text(self.primary.flush())
                        self.cb.on_finished()
                        break
                    continue
                self.process_block(block)
                if time.monotonic() - last_wpm > 1.0:
                    last_wpm = time.monotonic()
                    self._wpm_tick()
        except Exception as exc:  # noqa: BLE001 - keep the app alive, report
            log.exception("decode engine crashed")
            self.cb.on_banner(f"Decoder stopped: {exc}")
