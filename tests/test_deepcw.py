"""Unit & DSP tests for the DeepCW engine port."""
import math

import numpy as np
import pytest

from conftest import cer
from morsemate import deepcw, dsp, morse
from morsemate.paths import models_dir

TEXT = "CQ CQ DE VU3INI VU3INI K"


@pytest.mark.parametrize("name", ["model.onnx", "model_narrow.onnx"])
def test_onnx_models_load_and_match_metadata(name):
    import onnxruntime as ort
    info = deepcw.load_model_info(models_dir() / name)
    sess = ort.InferenceSession(str(info.path), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    out = sess.get_outputs()[0]
    assert inp.name == info.meta["onnx_input_name"] == "spectrogram"
    assert out.name == info.meta["onnx_output_name"] == "log_probs"
    assert inp.shape[1] == info.meta["channel_count"]
    assert inp.shape[3] == info.meta["spectrogram_frequency_bins"]
    assert info.meta["num_classes"] == len(info.meta["chars"]) + 1
    assert info.meta["blank_index"] == len(info.meta["chars"])
    assert info.sample_rate == 3200


def test_metadata_validation_rejects_missing_keys(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text('{"chars": []}')
    with pytest.raises(ValueError):
        deepcw.load_metadata(p)


def _reference_spectrogram(audio, meta):
    """Literal per-frame loop from e04/deepcw-engine examples/python/decode_morse.py."""
    fft_length, hop = int(meta["fft_length"]), int(meta["hop_length"])
    sr = int(meta["sample_rate"])
    start, stop = deepcw.frequency_bin_range(sr, fft_length, meta["spectrogram_min_freq_hz"],
                                             meta["spectrogram_max_freq_hz"])
    pad = fft_length // 2
    audio = np.pad(audio, (pad, pad), mode="reflect")
    window = np.hanning(fft_length + 1)[:-1].astype(np.float32)
    frames = 1 + (len(audio) - fft_length) // hop
    spec = np.empty((frames, stop - start), np.float32)
    for i in range(frames):
        s = i * hop
        spec[i] = np.abs(np.fft.rfft(audio[s:s + fft_length] * window, n=fft_length)[start:stop])
    return spec


@pytest.mark.parametrize("name", ["model.onnx", "model_narrow.onnx"])
def test_spectrogram_preprocessing_matches_reference(name):
    meta = deepcw.load_model_info(models_dir() / name).meta
    audio = morse.synthesize("TEST", 20, 800, 3200, snr_db=5, seed=3)
    ours = deepcw.stft_magnitude(audio, meta)
    ref = _reference_spectrogram(audio, meta)
    assert ours.shape == ref.shape
    assert ours.shape[1] == meta["spectrogram_frequency_bins"]
    assert np.allclose(ours, ref, rtol=1e-4, atol=1e-5)
    net = deepcw.audio_to_spectrogram(audio, meta)
    assert net.shape == (1, 1, ref.shape[0], ref.shape[1]) and net.dtype == np.float32


def test_noise_q90_log1p_normalisation():
    meta = deepcw.load_model_info(models_dir() / "model.onnx").meta
    rng = np.random.default_rng(0)
    spec = rng.rayleigh(2.0, size=(400, 65)).astype(np.float32)
    level = deepcw.noise_level(spec, 0.9)
    # for Rayleigh(sigma) data the corrected q90 estimates sigma
    assert level == pytest.approx(2.0, rel=0.05)
    norm = deepcw.normalize_spectrogram(spec, meta)
    assert np.allclose(norm, np.log1p(spec / np.float32(level)), atol=1e-6)
    with pytest.raises(ValueError):
        deepcw.normalize_spectrogram(spec, {"normalization": "minmax"})


def test_ctc_blank_and_repeat_collapsing():
    chars = ["A", "B", " "]
    blank = 3
    assert deepcw.ctc_collapse([3, 0, 0, 3, 0, 1, 1, 3, 3], chars, blank) == "AAB"
    assert deepcw.ctc_collapse([0, 0, 0], chars, blank) == "A"
    assert deepcw.ctc_collapse([3, 3, 3], chars, blank) == ""
    # greedy decoder spans: repeats merge, blanks split
    scores = np.full((7, 4), -10.0, np.float32)
    for t, c in enumerate([0, 0, 3, 0, 1, 1, 3]):
        scores[t, c] = 0.0
    spans, _ = deepcw.decode_ctc_greedy(scores, chars, blank, 2, 10, "none", 0)
    assert [s.char for s in spans] == ["A", "A", "B"]
    assert (spans[0].start_frame, spans[0].end_frame) == (0, 1)


def test_beam_search_agrees_with_greedy_on_peaked_posteriors():
    chars = ["A", "B", " "]
    path = [3, 0, 0, 3, 2, 3, 1, 3, 1, 3]
    lp = np.full((len(path), 4), math.log(0.01), np.float32)
    for t, c in enumerate(path):
        lp[t, c] = math.log(0.97)
    assert deepcw.decode_ctc_beam(lp, chars, 3, beam_width=6) == "A BB"


@pytest.mark.parametrize("wpm", [15, 25, 35])
@pytest.mark.parametrize("snr", [None, 3, -3])
def test_synthetic_decoding_standard_model(cpu_runner, wpm, snr):
    info, run = cpu_runner("model.onnx")
    audio = morse.synthesize(TEXT, wpm, 800, 3200, snr_db=snr, seed=wpm)
    out = deepcw.decode_audio(audio, info.meta, run)
    assert cer(TEXT, out) <= 0.05, out


@pytest.mark.parametrize("wpm", [15, 25, 35])
def test_synthetic_decoding_narrow_model(cpu_runner, wpm):
    info, run = cpu_runner("model_narrow.onnx")
    audio = morse.synthesize(TEXT, wpm, 800, 3200, snr_db=0, seed=wpm + 1)
    out = deepcw.decode_audio(audio, info.meta, run)
    assert cer(TEXT, out) <= 0.10, out


def test_full_chain_from_48k_device_audio(cpu_runner):
    """48 kHz audio at 650 Hz with an interferer -> conditioner -> shift -> band-pass -> DeepCW."""
    info, run = cpu_runner("model.onnx")
    text = "VU3INI DE W1AW 5NN TU"
    sig = morse.synthesize(text, 22, 650, 48000, snr_db=-3, seed=3)
    sig = sig + np.resize(morse.synthesize("EEEEE TTTTT EEEEE", 30, 950, 48000, seed=4), len(sig))
    cond = dsp.InputConditioner(48000)
    ch = dsp.DecodeChannel(dsp.ChannelConfig(650, info.centre_hz, 150))
    dec = deepcw.StreamingDeepCW(info.meta, run)
    got = ""
    for i in range(0, len(sig), 1000):
        for u in dec.push(ch.process(cond.process(sig[i:i + 1000]))):
            got += u.committed
    got += dec.flush().committed
    assert cer(text, got) <= 0.05, got


def test_streaming_small_blocks_match_one_shot_and_reports_tentative(cpu_runner):
    info, run = cpu_runner("model.onnx")
    audio = morse.synthesize(TEXT, 20, 800, 3200, snr_db=6, seed=9)
    one_shot = deepcw.decode_audio(audio, info.meta, run)
    dec = deepcw.StreamingDeepCW(info.meta, run)
    committed, tentatives = "", []
    for i in range(0, len(audio), 160):
        for u in dec.push(audio[i:i + 160]):
            committed += u.committed
            tentatives.append(u.pending)
    committed += dec.flush().committed
    assert committed.strip() == one_shot
    assert any(t.strip() for t in tentatives), "expected tentative (dimmed) text while streaming"


def test_streaming_memory_is_bounded(cpu_runner):
    info, run = cpu_runner("model_narrow.onnx")
    dec = deepcw.StreamingDeepCW(info.meta, run)
    block = morse.synthesize("TEST DE VU3INI ", 25, 800, 3200, seed=2)
    for _ in range(20):          # ~ 2 minutes of audio
        dec.push(block)
    assert len(dec._audio) <= int((deepcw.MAX_SEGMENT_SECONDS + 3) * 3200)
    assert len(dec.stitcher.weights) < 2000


def test_confidence_and_snr_reported(cpu_runner):
    info, run = cpu_runner("model.onnx")
    dec = deepcw.StreamingDeepCW(info.meta, run)
    ups = dec.push(morse.synthesize(TEXT, 20, 800, 3200, snr_db=10, seed=1))
    with_text = [u for u in ups if u.committed.strip()]
    assert with_text and 0 < with_text[0].confidence <= 1
    assert all(u.snr_db == u.snr_db for u in ups)  # no NaN
    assert max(u.snr_db for u in ups) > 6


def test_beam_mode_streaming_runs(cpu_runner):
    info, run = cpu_runner("model.onnx")
    dec = deepcw.StreamingDeepCW(info.meta, run, beam_width=4)
    out = ""
    for u in dec.push(morse.synthesize(TEXT, 25, 800, 3200, seed=1)):
        out += u.committed
    out += dec.flush().committed
    assert cer(TEXT, out) <= 0.05
