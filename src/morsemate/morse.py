"""Morse code tables, prosigns, Wabun, timing and audio synthesis."""
from __future__ import annotations

import numpy as np

MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.",
    "G": "--.", "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..",
    "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "/": "-..-.", "=": "-...-",
    "+": ".-.-.", "-": "-....-", "'": ".----.", "(": "-.--.", ")": "-.--.-",
    ":": "---...", "@": ".--.-.", "\"": ".-..-.", "!": "-.-.--", "&": ".-...",
}

# Prosigns written as <XX> in text; value is the run-together element string.
PROSIGNS = {
    "<AR>": ".-.-.", "<SK>": "...-.-", "<BT>": "-...-", "<KN>": "-.--.",
    "<AS>": ".-...", "<BK>": "-...-.-", "<CT>": "-.-.-", "<SN>": "...-.",
    "<HH>": "........", "<SOS>": "...---...",
}

REVERSE = {v: k for k, v in MORSE.items()}
REVERSE_PROSIGN = {v: k for k, v in PROSIGNS.items()}

# Wabun (Japanese kana) code - display option only.
WABUN = {
    ".-": "イ", ".-.-": "ロ", "-...": "ハ", "-.-.": "ニ", "-..": "ホ", ".": "ヘ",
    "..-..": "ト", "..-.": "チ", "--.": "リ", "....": "ヌ", "-.--.": "ル",
    ".---": "ヲ", "-.-": "ワ", ".-..": "カ", "--": "ヨ", "-.": "タ", "---": "レ",
    "---.": "ソ", ".--.": "ツ", "--.-": "ネ", ".-.": "ナ", "...": "ラ", "-": "ム",
    "..-": "ウ", ".-..-": "ヰ", "..--": "ノ", ".-...": "オ", "...-": "ク",
    ".--": "ヤ", "-..-": "マ", "-.--": "ケ", "--..": "フ", "----": "コ",
    "-.---": "エ", ".-.--": "テ", "--.--": "ア", "-.-.-": "サ", "-.-..": "キ",
    "-..--": "ユ", "-...-": "メ", "..-.-": "ミ", "--.-.": "シ", ".--..": "ヱ",
    "--..-": "ヒ", "-..-.": "モ", ".---.": "セ", "---.-": "ス", ".-.-.": "ン",
    "..": "゛", "..--.": "゜",
}

# Characters both Icom (0x17) and Yaesu (KM) keyers accept.
RIG_SAFE_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?.,=-+@ ")


def normalise_text(text: str) -> str:
    """Upper-case and strip characters a rig keyer cannot send."""
    out = []
    i = 0
    text = text.upper()
    while i < len(text):
        if text[i] == "<":
            end = text.find(">", i)
            if end > i and text[i:end + 1] in PROSIGNS:
                out.append(text[i:end + 1])
                i = end + 1
                continue
        ch = text[i]
        if ch in MORSE or ch == " ":
            out.append(ch)
        elif ch in "\r\n\t":
            out.append(" ")
        i += 1
    return "".join(out)


def prosigns_to_rig(text: str, icom: bool) -> str:
    """Rigs have no prosign syntax: map common ones to equivalent characters.

    <AR> -> '+', <BT> -> '=', <KN> -> '(' is unsupported so becomes 'KN', <SK> -> 'SK'.
    """
    mapping = {"<AR>": "+", "<BT>": "=", "<KN>": "KN", "<SK>": "SK", "<AS>": "AS",
               "<BK>": "BK", "<CT>": "CT", "<SN>": "SN", "<HH>": "", "<SOS>": "SOS"}
    for k, v in mapping.items():
        text = text.replace(k, v)
    if icom:
        # Icom 0x17 accepts '^' to join characters into a prosign; keep simple mapping.
        pass
    return "".join(c for c in text if c in RIG_SAFE_CHARS)


def text_to_elements(text: str) -> list[tuple[bool, int]]:
    """Return list of (key_down, units) for the text using PARIS timing."""
    elements: list[tuple[bool, int]] = []
    tokens: list[str] = []
    i = 0
    text = normalise_text(text)
    while i < len(text):
        if text[i] == "<":
            end = text.find(">", i)
            tokens.append(text[i:end + 1])
            i = end + 1
        else:
            tokens.append(text[i])
            i += 1
    for t_index, tok in enumerate(tokens):
        if tok == " ":
            if elements and not elements[-1][0]:
                elements[-1] = (False, 7)
            else:
                elements.append((False, 7))
            continue
        code = PROSIGNS.get(tok) or MORSE.get(tok)
        if not code:
            continue
        for e_index, sym in enumerate(code):
            elements.append((True, 1 if sym == "." else 3))
            if e_index < len(code) - 1:
                elements.append((False, 1))
        nxt = tokens[t_index + 1] if t_index + 1 < len(tokens) else None
        if nxt is not None and nxt != " ":
            elements.append((False, 3))
    return elements


def dit_seconds(wpm: float) -> float:
    return 1.2 / max(1.0, float(wpm))


def duration_seconds(text: str, wpm: float) -> float:
    units = sum(u for _, u in text_to_elements(text))
    return units * dit_seconds(wpm)


def synthesize(text: str, wpm: float = 20.0, pitch_hz: float = 700.0, sample_rate: int = 8000,
               snr_db: float | None = None, lead_s: float = 0.5, tail_s: float = 0.5,
               rise_ms: float = 5.0, seed: int | None = 0, amplitude: float = 0.5) -> np.ndarray:
    """Generate a CW audio signal (float32) with optional AWGN at an SNR in the full band."""
    dit = dit_seconds(wpm)
    env_parts = [np.zeros(int(lead_s * sample_rate), np.float32)]
    for down, units in text_to_elements(text):
        n = int(round(units * dit * sample_rate))
        env_parts.append(np.full(n, 1.0 if down else 0.0, np.float32))
    env_parts.append(np.zeros(int(tail_s * sample_rate), np.float32))
    env = np.concatenate(env_parts)
    ramp = max(1, int(rise_ms * 1e-3 * sample_rate))
    kernel = np.hanning(ramp * 2 + 1).astype(np.float32)
    kernel /= kernel.sum()
    env = np.convolve(env, kernel, mode="same").astype(np.float32)
    t = np.arange(len(env), dtype=np.float32) / sample_rate
    sig = amplitude * env * np.sin(2 * np.pi * pitch_hz * t).astype(np.float32)
    if snr_db is not None:
        rng = np.random.default_rng(seed)
        sig_power = (amplitude ** 2) / 2.0
        noise_power = sig_power / (10 ** (snr_db / 10.0))
        sig = sig + rng.normal(0, np.sqrt(noise_power), len(sig)).astype(np.float32)
    return sig.astype(np.float32)


def decode_elements(code: str, wabun: bool = False) -> str:
    if wabun and code in WABUN:
        return WABUN[code]
    if code in REVERSE:
        return REVERSE[code]
    if code in REVERSE_PROSIGN:
        return REVERSE_PROSIGN[code]
    return "*"
