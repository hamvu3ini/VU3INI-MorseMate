"""DSP building blocks, fallback decoder, noise reduction and Morse utilities."""
import numpy as np
import pytest

from conftest import cer
from morsemate import denoise, dsp, morse
from morsemate.dspdecoder import GoertzelDecoder


def tone_freq(x, fs):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / fs)[np.argmax(spec)]


def test_streaming_resampler_rate_and_continuity():
    fs_in, fs_out = 48000, 9600
    x = np.sin(2 * np.pi * 440 * np.arange(fs_in) / fs_in).astype(np.float32)
    r = dsp.StreamingResampler(fs_in, fs_out)
    y = np.concatenate([r.process(x[i:i + 733]) for i in range(0, len(x), 733)])
    assert abs(len(y) - fs_out) <= 2
    assert tone_freq(y, fs_out) == pytest.approx(440, abs=3)
    assert np.max(np.abs(np.diff(y))) < 0.35   # no discontinuities at block joins


@pytest.mark.parametrize("marker", [450.0, 650.0, 1100.0])
def test_frequency_shifter_moves_marker_to_800(marker):
    fs = dsp.WORK_RATE
    x = np.sin(2 * np.pi * marker * np.arange(fs) / fs).astype(np.float32)
    sh = dsp.FrequencyShifter(fs, 800 - marker)
    y = np.concatenate([sh.process(x[i:i + 500]) for i in range(0, fs, 500)])
    assert tone_freq(y[500:], fs) == pytest.approx(800, abs=5)


def test_decode_channel_rejects_adjacent_signal():
    fs = dsp.WORK_RATE
    t = np.arange(fs * 2) / fs
    wanted = np.sin(2 * np.pi * 700 * t)
    qrm = np.sin(2 * np.pi * 1000 * t)
    ch = dsp.DecodeChannel(dsp.ChannelConfig(700, 800, 150))
    y = ch.process((wanted + qrm).astype(np.float32))[1000:]
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    f = np.fft.rfftfreq(len(y), 1 / dsp.MODEL_RATE)
    on = spec[np.argmin(abs(f - 800))]
    off = spec[np.argmin(abs(f - 1100))]
    assert 20 * np.log10(on / off) > 40


def test_autotune_snaps_to_peak():
    fs = dsp.WORK_RATE
    x = (np.sin(2 * np.pi * 733 * np.arange(fs * 2) / fs) + 0.01 * np.random.default_rng(1).normal(size=fs * 2))
    an = dsp.WaterfallAnalyzer()
    rows = an.process(x.astype(np.float32))
    assert rows and len(rows[0]) == len(an.band_freqs)
    assert an.band_freqs[0] >= 195 and an.band_freqs[-1] <= 1505
    assert an.peak_near(700, 150) == pytest.approx(733, abs=3)


@pytest.mark.parametrize("wpm", [15, 25, 35])
def test_wpm_estimation(wpm):
    x = morse.synthesize("PARIS PARIS CQ TEST", wpm, 800, 3200, snr_db=10, seed=wpm)
    est = dsp.estimate_wpm(x, 3200, 800)
    assert est == pytest.approx(wpm, rel=0.15)


@pytest.mark.parametrize("wpm", [15, 25, 35])
def test_goertzel_fallback_decoder(wpm):
    text = "CQ CQ DE VU3INI K"
    x = morse.synthesize(text, wpm, 700, dsp.WORK_RATE, snr_db=0, seed=1)
    ch = dsp.DecodeChannel(dsp.ChannelConfig(700, 800, 200))
    d = GoertzelDecoder(initial_wpm=20)
    out = ""
    for i in range(0, len(x), 960):
        for u in d.push(ch.process(x[i:i + 960])):
            out += u.committed
    out += d.flush().committed
    assert cer(text, out) <= 0.12, out
    assert d.wpm == pytest.approx(wpm, rel=0.15)


def test_hamnoise_neural_denoiser_runs_and_reduces_noise():
    dn = denoise.make_denoiser(1.0)
    assert dn.name.startswith("HamNoise"), "bundled HamNoise library should load"
    rng = np.random.default_rng(0)
    noise = (0.05 * rng.normal(size=dsp.WORK_RATE * 3)).astype(np.float32)
    out = np.concatenate([dn.process(noise[i:i + 1000]) for i in range(0, len(noise), 1000)])
    assert len(out) > 0.9 * len(noise)
    assert dsp.rms_db(out) < dsp.rms_db(noise) - 6


def test_spectral_denoiser_fallback():
    dn = denoise.SpectralWrapper(0.8)
    x = morse.synthesize("TEST", 20, 800, dsp.WORK_RATE, snr_db=0, seed=1)
    y = dn.process(x)
    assert len(y) > 0 and np.isfinite(y).all()


def test_morse_timing_paris():
    # PARIS + word gap = 50 units
    assert sum(u for _, u in morse.text_to_elements("PARIS ")) == 50
    assert morse.duration_seconds("PARIS ", 20) == pytest.approx(3.0, rel=1e-6)


def test_prosign_and_normalisation():
    assert morse.normalise_text("cq de vu3ini <ar> ~") == "CQ DE VU3INI <AR> "
    assert morse.prosigns_to_rig("TU <SK> <AR> <BT>", icom=True) == "TU SK + ="
    assert morse.decode_elements(".-") == "A"
    assert morse.decode_elements(".-", wabun=True) == "イ"
