"""DeepCW neural CW decoder (e04/deepcw-engine, MIT).

This is a faithful port of the reference ``examples/python/decode_morse.py``
pipeline (STFT magnitude spectrogram -> ``noise_q90_log1p`` normalisation ->
ONNX CTC model -> posterior stitching across overlapping windows -> greedy CTC
with word-boundary insertion), restructured for live streaming:

* audio arrives in arbitrary blocks at the model sample rate (3200 Hz),
* every STEP_SECONDS a window of up to MAX_SEGMENT_SECONDS is inferred,
* *committed* text (frozen, will not change) and *pending* text (tentative,
  shown dimmed) are reported separately,
* old audio and posterior rows are dropped so memory stays bounded forever.

Optional CTC prefix beam search is provided for tentative text and for
whole-file decoding.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

NOISE_LEVEL_MIN_RELATIVE_TO_PEAK = 1e-3
NOISE_LEVEL_MIN = 1e-5
MAX_SEGMENT_SECONDS = 12.0
MIN_PENDING_SECONDS = 2.0
STEP_SECONDS = 1.0
STITCH_LEFT_CONTEXT_SECONDS = 4.0
STITCH_FREEZE_GUARD_SECONDS = 2.0
STITCH_LEFT_RAMP_SECONDS = 2.0
STITCH_RIGHT_RAMP_SECONDS = 1.0
STITCH_DILATION_FRAMES = 1
WORD_BOUNDARY_BLANK_HOPS = 134
MIN_VIEW_WEIGHT = 1e-3
UNCOVERED_LOG_PROB = -30.0


# --------------------------------------------------------------------------- metadata
@dataclass
class ModelInfo:
    path: Path
    meta: dict

    @property
    def sample_rate(self) -> int:
        return int(self.meta["sample_rate"])

    @property
    def min_hz(self) -> float:
        return float(self.meta["spectrogram_min_freq_hz"])

    @property
    def max_hz(self) -> float:
        return float(self.meta["spectrogram_max_freq_hz"])

    @property
    def centre_hz(self) -> float:
        return (self.min_hz + self.max_hz) / 2.0

    @property
    def is_narrow(self) -> bool:
        return (self.max_hz - self.min_hz) < 200


def load_metadata(path: Path | str) -> dict:
    with Path(path).open("r", encoding="utf-8") as f:
        meta = json.load(f)
    required = ["chars", "blank_index", "sample_rate", "fft_length", "hop_length",
                "spectrogram_min_freq_hz", "spectrogram_max_freq_hz", "spectrogram_frequency_bins",
                "normalization", "onnx_input_name", "onnx_output_name", "num_classes"]
    missing = [k for k in required if k not in meta]
    if missing:
        raise ValueError(f"Model metadata missing keys: {missing}")
    return meta


def load_model_info(model_path: Path | str, meta_path: Path | str | None = None) -> ModelInfo:
    model_path = Path(model_path)
    meta_path = Path(meta_path) if meta_path else model_path.with_name(model_path.name + ".json")
    return ModelInfo(model_path, load_metadata(meta_path))


# --------------------------------------------------------------------------- preprocessing
def frequency_bin_range(sample_rate: int, fft_length: int, min_hz: float, max_hz: float) -> tuple[int, int]:
    bin_hz = sample_rate / fft_length
    start_bin = int(math.ceil(min_hz / bin_hz))
    stop_bin = int(math.floor(max_hz / bin_hz)) + 1
    return start_bin, stop_bin


def stft_magnitude(audio: np.ndarray, meta: dict) -> np.ndarray:
    """Centered (reflect-padded) Hann STFT magnitude restricted to the model band.

    Vectorised equivalent of the reference per-frame loop. Returns [time, bins]."""
    fft_length = int(meta["fft_length"])
    hop_length = int(meta["hop_length"])
    sample_rate = int(meta["sample_rate"])
    expected_bins = int(meta["spectrogram_frequency_bins"])
    start_bin, stop_bin = frequency_bin_range(sample_rate, fft_length,
                                              float(meta["spectrogram_min_freq_hz"]),
                                              float(meta["spectrogram_max_freq_hz"]))
    if stop_bin - start_bin != expected_bins:
        raise ValueError(f"Metadata expects {expected_bins} bins, computed {stop_bin - start_bin}")
    audio = np.asarray(audio, dtype=np.float32)
    if len(audio) < fft_length:
        raise ValueError(f"Audio is too short for fft_length={fft_length}")
    pad = fft_length // 2
    padded = np.pad(audio, (pad, pad), mode="reflect")
    window = np.hanning(fft_length + 1)[:-1].astype(np.float32)
    frames = 1 + (len(padded) - fft_length) // hop_length
    idx = np.arange(fft_length)[None, :] + hop_length * np.arange(frames)[:, None]
    spectrum = np.fft.rfft(padded[idx] * window, n=fft_length, axis=1)
    return np.abs(spectrum[:, start_bin:stop_bin]).astype(np.float32)


def noise_level(spectrogram: np.ndarray, quantile: float) -> float:
    flat = np.sort(spectrogram.reshape(-1))
    if len(flat) == 0:
        return NOISE_LEVEL_MIN
    rayleigh_factor = math.sqrt(-2.0 * math.log(1.0 - quantile))
    return max(float(flat[math.floor(quantile * (len(flat) - 1))]) / rayleigh_factor,
               float(flat[-1]) * NOISE_LEVEL_MIN_RELATIVE_TO_PEAK,
               NOISE_LEVEL_MIN)


def normalize_spectrogram(spectrogram: np.ndarray, meta: dict) -> np.ndarray:
    """``noise_qNN_log1p``: divide by a Rayleigh-corrected noise quantile then log1p."""
    norm = meta.get("normalization")
    if not (isinstance(norm, str) and norm.startswith("noise_q") and norm.endswith("_log1p")):
        raise ValueError(f"Unsupported normalization: {norm}")
    quantile = float(meta.get("noise_level_quantile", 0.9))
    if spectrogram.size == 0:
        return spectrogram.astype(np.float32, copy=False)
    level = noise_level(spectrogram, quantile)
    return np.log1p(spectrogram / np.float32(level)).astype(np.float32, copy=False)


def audio_to_spectrogram(audio: np.ndarray, meta: dict) -> np.ndarray:
    """[1, 1, time, frequency] float32 network input."""
    return normalize_spectrogram(stft_magnitude(audio, meta), meta)[np.newaxis, np.newaxis, :, :]


def spectrogram_snr_db(audio: np.ndarray, meta: dict) -> float:
    """Rough in-band SNR: 95th percentile frame peak vs noise floor."""
    try:
        spec = stft_magnitude(audio, meta)
    except ValueError:
        return float("nan")
    level = noise_level(spec, float(meta.get("noise_level_quantile", 0.9)))
    peak = float(np.percentile(spec.max(axis=1), 95))
    return 20.0 * math.log10(max(peak, 1e-9) / max(level, 1e-9))


# --------------------------------------------------------------------------- CTC helpers
@dataclass
class Span:
    char: str
    start_frame: int
    end_frame: int
    prob: float = 1.0


@dataclass
class LaneText:
    text: str
    prepend_space: bool
    confidence: float = 1.0


def smoothstep(value: np.ndarray) -> np.ndarray:
    t = np.clip(value, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def log_softmax(values: np.ndarray) -> np.ndarray:
    peak = values.max(axis=-1, keepdims=True)
    return values - (peak + np.log(np.exp(values - peak).sum(axis=-1, keepdims=True)))


def to_dilated_log_probs(logits: np.ndarray, blank_index: int) -> np.ndarray:
    log_probs = log_softmax(logits.astype(np.float32))
    radius = STITCH_DILATION_FRAMES
    padded = np.pad(log_probs, ((radius, radius), (0, 0)), constant_values=-np.inf)
    dilated = np.max([padded[o:o + len(log_probs)] for o in range(2 * radius + 1)], axis=0)
    dilated[:, blank_index] = log_probs[:, blank_index]
    return log_softmax(dilated)


def ctc_collapse(indices: np.ndarray | list[int], chars: list[str], blank_index: int) -> str:
    """Standard CTC collapse: merge repeats, then remove blanks."""
    out = []
    prev = -1
    for i in indices:
        i = int(i)
        if i != prev and i != blank_index and 0 <= i < len(chars):
            out.append(chars[i])
        prev = i
    return "".join(out)


def decode_ctc_greedy(scores: np.ndarray, chars: list[str], blank_index: int, space_index: int,
                      word_boundary_frames: int, previous_symbol: str, blank_frames: int
                      ) -> tuple[list[Span], np.ndarray]:
    argmax = scores.argmax(axis=-1)
    indices = argmax.copy()
    frame_count = len(indices)
    if space_index >= 0:
        previous = -2 if previous_symbol == "char" else space_index if previous_symbol == "space" else -1
        frame = 0
        while frame < frame_count:
            if indices[frame] != blank_index:
                previous = int(indices[frame])
                frame += 1
                continue
            run_start = frame
            while frame < frame_count and indices[frame] == blank_index:
                frame += 1
            following = int(indices[frame]) if frame < frame_count else -1
            run_length = frame - run_start + (blank_frames if run_start == 0 else 0)
            if (run_length >= word_boundary_frames and previous not in (-1, space_index)
                    and following >= 0 and following != space_index):
                indices[run_start:frame] = space_index
    probs = np.exp(np.max(scores, axis=-1))
    spans: list[Span] = []
    previous_index = -1
    active: Span | None = None
    for frame, index in enumerate(indices):
        index = int(index)
        if index == blank_index:
            previous_index = -1
            active = None
            continue
        if index == previous_index:
            if active is not None:
                active.end_frame = frame
                active.prob = max(active.prob, float(probs[frame]))
            continue
        previous_index = index
        if index >= len(chars):
            active = None
            continue
        active = Span(chars[index], frame, frame, float(probs[frame]))
        spans.append(active)
    return spans, argmax


def decode_ctc_beam(log_probs: np.ndarray, chars: list[str], blank_index: int, beam_width: int = 8,
                    prune_log_prob: float = -12.0) -> str:
    """CTC prefix beam search over [time, class] log-probabilities."""
    neg_inf = -float("inf")

    def lse(a: float, b: float) -> float:
        if a == neg_inf:
            return b
        if b == neg_inf:
            return a
        m = max(a, b)
        return m + math.log(math.exp(a - m) + math.exp(b - m))

    beams: dict[tuple, tuple[float, float]] = {(): (0.0, neg_inf)}  # prefix -> (p_blank, p_nonblank)
    for t in range(log_probs.shape[0]):
        row = log_probs[t]
        candidates = np.where(row > prune_log_prob)[0]
        nxt: dict[tuple, list[float]] = {}

        def add(prefix: tuple, pb: float, pnb: float) -> None:
            cur = nxt.setdefault(prefix, [neg_inf, neg_inf])
            cur[0] = lse(cur[0], pb)
            cur[1] = lse(cur[1], pnb)

        for prefix, (pb, pnb) in beams.items():
            total = lse(pb, pnb)
            for c in candidates:
                c = int(c)
                p = float(row[c])
                if c == blank_index:
                    add(prefix, total + p, neg_inf)
                    continue
                last = prefix[-1] if prefix else None
                new_prefix = prefix + (c,)
                if c == last:
                    add(new_prefix, neg_inf, pb + p)
                    add(prefix, neg_inf, pnb + p)
                else:
                    add(new_prefix, neg_inf, total + p)
        ranked = sorted(nxt.items(), key=lambda kv: lse(kv[1][0], kv[1][1]), reverse=True)[:beam_width]
        beams = {k: (v[0], v[1]) for k, v in ranked}
    best = max(beams.items(), key=lambda kv: lse(kv[1][0], kv[1][1]))[0]
    text = "".join(chars[i] for i in best if 0 <= i < len(chars))
    return " ".join(text.split())


def to_lane_text(spans: list[Span], prepend_space: bool) -> LaneText:
    output: list[str] = []
    has_leading_space = prepend_space
    pending_space = False
    probs = []
    for span in spans:
        if span.char.isspace():
            if not output:
                has_leading_space = True
            else:
                pending_space = True
            continue
        if pending_space:
            output.append(" ")
            pending_space = False
        output.append(span.char)
        probs.append(span.prob)
    conf = float(np.mean(probs)) if probs else 1.0
    return LaneText("".join(output), has_leading_space, conf)


# --------------------------------------------------------------------------- stitcher
class PosteriorStitcher:
    def __init__(self, meta: dict) -> None:
        self.chars = list(meta["chars"])
        self.blank_index = int(meta["blank_index"])
        self.space_index = self.chars.index(" ") if " " in self.chars else -1
        self.class_count = int(meta["num_classes"])
        stride = int(meta.get("output_time_stride", 1))
        self.hop_length = int(meta["hop_length"]) * stride
        sample_rate = int(meta["sample_rate"])
        self.frames_per_second = sample_rate / self.hop_length
        self.max_segment_samples = int(MAX_SEGMENT_SECONDS * sample_rate)
        self.left_context_frames = round(STITCH_LEFT_CONTEXT_SECONDS * sample_rate / self.hop_length)
        self.freeze_guard_frames = round(STITCH_FREEZE_GUARD_SECONDS * sample_rate / self.hop_length)
        self.word_boundary_frames = math.ceil(WORD_BOUNDARY_BLANK_HOPS / stride)
        self.reset()

    def reset(self) -> None:
        self.row_base = 0
        self.sums = np.zeros((0, self.class_count), dtype=np.float32)
        self.weights = np.zeros(0, dtype=np.float32)
        self.covered_end = 0
        self.frozen_end = 0
        self.committed_end = 0
        self.previous_symbol = "none"
        self.blank_frames = 0
        self.has_committed_text = False

    @property
    def context_start_frame(self) -> int:
        return max(0, self.frozen_end - self.left_context_frames)

    def window_start_frame(self, end_sample: int) -> int:
        return max(self.context_start_frame, math.ceil((end_sample - self.max_segment_samples) / self.hop_length))

    def add_window(self, start_frame: int, logits: np.ndarray, is_final: bool) -> None:
        frame_count = len(logits)
        if frame_count <= 0:
            if is_final:
                self.frozen_end = self.covered_end
            return
        end_frame = start_frame + frame_count
        self._ensure_rows(end_frame)
        log_probs = to_dilated_log_probs(logits, self.blank_index)
        frames = np.arange(max(0, self.frozen_end - start_frame, self.row_base - start_frame), frame_count)
        if len(frames) == 0:
            return
        left_seconds = np.inf if start_frame == 0 else frames / self.frames_per_second
        right_seconds = np.inf if is_final else (frame_count - 1 - frames) / self.frames_per_second
        weights = np.maximum(MIN_VIEW_WEIGHT,
                             smoothstep(left_seconds / STITCH_LEFT_RAMP_SECONDS)
                             * smoothstep(right_seconds / STITCH_RIGHT_RAMP_SECONDS)).astype(np.float32)
        weights = np.broadcast_to(weights, frames.shape)
        rows = start_frame + frames - self.row_base
        self.sums[rows] += weights[:, None] * log_probs[frames]
        self.weights[rows] += weights
        self.covered_end = max(self.covered_end, end_frame)
        if is_final:
            self.frozen_end = self.covered_end
        else:
            self.frozen_end = max(self.frozen_end, end_frame - self.freeze_guard_frames)

    def pending_scores(self) -> np.ndarray:
        if self.covered_end <= self.committed_end:
            return np.zeros((0, self.class_count), np.float32)
        return self._read_scores(self.committed_end, self.covered_end)

    def take(self, final: bool = False) -> tuple[LaneText | None, LaneText]:
        start_frame = self.committed_end
        if self.covered_end - start_frame <= 0:
            return None, LaneText("", False)
        starts_word = not self.has_committed_text or self.previous_symbol == "space"
        spans, argmax = decode_ctc_greedy(self._read_scores(start_frame, self.covered_end), self.chars,
                                          self.blank_index, self.space_index, self.word_boundary_frames,
                                          self.previous_symbol, self.blank_frames)
        for span in spans:
            span.start_frame += start_frame
            span.end_frame += start_frame
        commit_limit = math.inf if final else self.frozen_end
        committed_count = 0
        for index, span in enumerate(spans):
            if span.end_frame + 1 >= commit_limit:
                break
            if not span.char.isspace():
                committed_count = index + 1
        committed: LaneText | None = None
        if committed_count > 0:
            committed = to_lane_text(spans[:committed_count], starts_word)
            self.has_committed_text = True
            self.committed_end = spans[committed_count - 1].end_frame + 1
            self.previous_symbol = "char"
            self.blank_frames = 0
        remaining = spans[committed_count:]
        next_character = next((s for s in remaining if not s.char.isspace()), None)
        release_end = min(self.covered_end if final else self.frozen_end,
                          next_character.start_frame if next_character else math.inf) - 1
        previous_symbol, blank_frames = self.previous_symbol, self.blank_frames
        frame = self.committed_end
        while frame < release_end:
            if argmax[frame - start_frame] == self.space_index:
                previous_symbol = "space"
                blank_frames = 0
            else:
                blank_frames += 1
            frame += 1
        if release_end > self.committed_end:
            self.previous_symbol, self.blank_frames = previous_symbol, blank_frames
            self.committed_end = int(release_end)
        self._drop_rows_before(self.committed_end)
        pending_spans = [s for s in remaining if s.end_frame >= self.committed_end]
        pending = to_lane_text(pending_spans, not self.has_committed_text or self.previous_symbol == "space")
        return committed, pending

    def _ensure_rows(self, end_frame: int) -> None:
        missing = end_frame - self.row_base - len(self.weights)
        if missing <= 0:
            return
        self.sums = np.concatenate([self.sums, np.zeros((missing, self.class_count), dtype=np.float32)])
        self.weights = np.concatenate([self.weights, np.zeros(missing, dtype=np.float32)])

    def _drop_rows_before(self, frame: int) -> None:
        drop = min(frame - self.row_base, len(self.weights))
        if drop <= 0:
            return
        self.sums = self.sums[drop:]
        self.weights = self.weights[drop:]
        self.row_base += drop

    def _read_scores(self, start_frame: int, end_frame: int) -> np.ndarray:
        rows = slice(start_frame - self.row_base, end_frame - self.row_base)
        weights = self.weights[rows]
        scores = np.full((end_frame - start_frame, self.class_count), UNCOVERED_LOG_PROB, dtype=np.float32)
        scores[:, self.blank_index] = 0.0
        covered = weights > 0
        scores[covered] = self.sums[rows][covered] / weights[covered, None]
        return scores


# --------------------------------------------------------------------------- decoders
RunFn = Callable[[np.ndarray], np.ndarray]


@dataclass
class DecodeUpdate:
    committed: str = ""            # newly finalised text (append to transcript)
    pending: str = ""              # current tentative tail (replace previous tentative)
    confidence: float = 1.0
    snr_db: float = float("nan")


@dataclass
class StreamingDeepCW:
    """Live decoder. ``run`` maps a [1,1,T,F] spectrogram to [1,T',C] logits."""
    meta: dict
    run: RunFn
    beam_width: int = 0                     # 0 = greedy tentative text, >0 = prefix beam
    confidence_threshold: float = 0.0       # committed chars below this are replaced by '_'
    stitcher: PosteriorStitcher = field(init=False)
    _audio: np.ndarray = field(init=False)
    _audio_base: int = field(init=False)    # absolute sample index of _audio[0]
    _total: int = field(init=False)         # absolute samples received
    _next_step: int = field(init=False)
    transcript: str = field(init=False)

    def __post_init__(self) -> None:
        self.stitcher = PosteriorStitcher(self.meta)
        self.sample_rate = int(self.meta["sample_rate"])
        self.step_samples = int(STEP_SECONDS * self.sample_rate)
        self.reset()

    def reset(self) -> None:
        self.stitcher.reset()
        self._audio = np.zeros(0, np.float32)
        self._audio_base = 0
        self._total = 0
        self._next_step = int(MIN_PENDING_SECONDS * self.sample_rate)
        self.transcript = ""

    # -- internals
    def _slice(self, start: int, end: int) -> np.ndarray:
        return self._audio[start - self._audio_base:end - self._audio_base]

    def _run_window(self, start_frame: int, end_sample: int, is_final: bool) -> DecodeUpdate:
        start_sample = start_frame * self.stitcher.hop_length
        start_sample = max(start_sample, self._audio_base)
        start_frame = start_sample // self.stitcher.hop_length
        start_sample = start_frame * self.stitcher.hop_length
        segment = self._slice(start_sample, end_sample)
        upd = DecodeUpdate()
        if len(segment) < int(self.meta["fft_length"]):
            return upd
        spec = audio_to_spectrogram(segment, self.meta)
        logits = np.asarray(self.run(spec))[0]
        self.stitcher.add_window(start_frame, logits, is_final)
        committed, pending = self.stitcher.take(is_final)
        if committed is not None and committed.text:
            text = committed.text
            if self.confidence_threshold > 0 and committed.confidence < self.confidence_threshold:
                text = "".join("_" if c != " " else c for c in text)
            text = (" " if committed.prepend_space and self.transcript else "") + text
            self.transcript += text
            upd.committed = text
            upd.confidence = committed.confidence
        if self.beam_width > 0:
            scores = self.stitcher.pending_scores()
            pend = decode_ctc_beam(scores, self.stitcher.chars, self.stitcher.blank_index,
                                   self.beam_width) if len(scores) else ""
            upd.pending = ((" " if pending.prepend_space and pend else "") + pend)
        else:
            upd.pending = (" " if pending.prepend_space and pending.text else "") + pending.text
        if upd.committed == "" and pending.text:
            upd.confidence = pending.confidence
        upd.snr_db = spectrogram_snr_db(segment[-min(len(segment), 3 * self.sample_rate):], self.meta)
        # drop audio no longer needed by any future window
        # (future windows start at >= max(context_start, next_end - max_segment))
        hop = self.stitcher.hop_length
        keep_from = max(self.stitcher.context_start_frame * hop,
                        end_sample + self.step_samples - self.stitcher.max_segment_samples) - 2 * hop
        keep_from = min(keep_from, end_sample)
        drop = keep_from - self._audio_base
        if drop > 0:
            self._audio = self._audio[drop:]
            self._audio_base += drop
        return upd

    # -- public API
    def push(self, samples: np.ndarray) -> list[DecodeUpdate]:
        """Feed audio at model sample rate; returns updates for each completed step."""
        samples = np.asarray(samples, np.float32)
        self._audio = np.concatenate([self._audio, samples])
        self._total += len(samples)
        updates = []
        while self._total >= self._next_step:
            end = self._next_step
            updates.append(self._run_window(self.stitcher.window_start_frame(end), end, False))
            self._next_step += self.step_samples
        return updates

    def flush(self) -> DecodeUpdate:
        """Finalise everything received so far (e.g. on stop / file end)."""
        out = DecodeUpdate()
        if self._total < int(self.meta["fft_length"]):
            return out
        while True:
            start_frame = max(self.stitcher.context_start_frame, self._audio_base // self.stitcher.hop_length)
            end_sample = min(self._total, start_frame * self.stitcher.hop_length + self.stitcher.max_segment_samples)
            is_final = end_sample >= self._total
            upd = self._run_window(start_frame, end_sample, is_final)
            out.committed += upd.committed
            out.confidence = upd.confidence
            out.snr_db = upd.snr_db
            if is_final:
                return out


def decode_audio(audio_3200: np.ndarray, meta: dict, run: RunFn) -> str:
    """Decode a complete clip (already at the model sample rate)."""
    dec = StreamingDeepCW(meta, run)
    text = ""
    for upd in dec.push(audio_3200):
        text += upd.committed
    text += dec.flush().committed
    return text.strip()
