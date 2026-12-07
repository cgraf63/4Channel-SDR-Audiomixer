"""Synthetische Empfangssignale für 4 Kanäle, zum Testen ohne Funkgeräte und Soundkarte.

Kanal 1: SSB-Stimme mit Bandrauschen
Kanal 2: CW mit 650 Hz Ton, Morsetext, QSB
Kanal 3: FT8-ähnliche Signale (8-FSK, 15-s-Zyklus) in breitem Rauschen
Kanal 4: SSB-Stimme (andere Tonhöhe) mit einem Träger bei 1450 Hz (für die Notch)
"""
import math

import numpy as np
from scipy.signal import sosfilt

from .dsp import FS, NCH, biquad

MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..",
    "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....",
    "7": "--...", "8": "---..", "9": "----.", "/": "-..-.",
}


def morse_keying(text, wpm=22):
    """Liste von (an/aus, Dauer in s)."""
    dot = 1.2 / wpm
    seq = []
    for word in text.split():
        for ch in word:
            for sym in MORSE.get(ch, ""):
                seq += [(True, dot if sym == "." else 3 * dot), (False, dot)]
            seq.append((False, 2 * dot))
        seq.append((False, 4 * dot))
    seq.append((False, 2.5))
    return seq


class Noise:
    """Empfängerrauschen, auf die ZF-Bandbreite begrenzt."""

    def __init__(self, rng, lo, hi, level_db, fs=FS):
        self.rng = rng
        self.g = 10 ** (level_db / 20)
        self.sos = np.array([biquad("hp", lo, 0.7, fs=fs), biquad("lp", hi, 0.7, fs=fs), biquad("lp", hi, 0.7, fs=fs)])
        self.zi = np.zeros((3, 2))

    def block(self, n):
        y, self.zi = sosfilt(self.sos, self.rng.standard_normal(n), zi=self.zi)
        return self.g * 3 * y


class Voice:
    def __init__(self, rng, f0=112, fs=FS):
        self.rng, self.fs, self.f0 = rng, fs, f0
        self.t = 0.0
        self.phase = 0.0
        self.talk = True
        self.next_switch = 2.0 + rng.random() * 2
        self.formants = [(600, 5.0, 1.0), (1500, 7.0, 0.45), (2500, 8.0, 0.22)]
        self.f_sos = [np.array([biquad("bp", f, q, fs=fs)]) for f, q, _ in self.formants]
        self.f_zi = [np.zeros((1, 2)) for _ in self.formants]

    def block(self, n):
        fs, t0 = self.fs, self.t
        tt = t0 + np.arange(n) / fs
        if t0 > self.next_switch:
            self.talk = not self.talk
            self.next_switch = t0 + (3 + self.rng.random() * 5 if self.talk else 1 + self.rng.random() * 3)
        syl = np.maximum(0, np.sin(2 * math.pi * 4.2 * tt + 1.8 * np.sin(1.3 * tt)))
        env = (syl ** 0.6) * (0.78 + 0.22 * np.sin(0.7 * tt)) if self.talk else np.zeros(n)
        f0 = self.f0 * (1 + 0.1 * math.sin(0.9 * t0))
        ph = self.phase + np.cumsum(np.full(n, f0 / fs))
        self.phase = float(ph[-1] % 1.0)
        buzz = 2 * (ph % 1.0) - 1
        v = np.zeros(n)
        for i, (_, _, gain) in enumerate(self.formants):
            y, self.f_zi[i] = sosfilt(self.f_sos[i], buzz, zi=self.f_zi[i])
            v += gain * y
        self.t = t0 + n / fs
        return v * env


class CW:
    def __init__(self, rng, pitch=650, text="CQ CQ DE HB9TEST HB9TEST K", wpm=22, fs=FS):
        self.fs, self.pitch = fs, pitch
        self.seq = morse_keying(text, wpm)
        self.i, self.left = 0, self.seq[0][1]
        self.env = 0.0
        self.t = 0.0

    def block(self, n):
        out = np.zeros(n)
        k = 0
        rise = 1 - math.exp(-1 / (0.004 * self.fs))       # ~4 ms Flanken, klickfrei
        while k < n:
            on, _ = self.seq[self.i]
            m = min(n - k, max(1, int(self.left * self.fs)))
            target = 1.0 if on else 0.0
            e = self.env + (target - self.env) * (1 - (1 - rise) ** np.arange(1, m + 1))
            out[k:k + m] = e
            self.env = float(e[-1])
            self.left -= m / self.fs
            if self.left <= 1e-9:
                self.i = (self.i + 1) % len(self.seq)
                self.left = self.seq[self.i][1]
            k += m
        tt = self.t + np.arange(n) / self.fs
        self.t += n / self.fs
        qsb = 0.6 + 0.4 * np.sin(2 * math.pi * 0.07 * tt)
        return out * qsb * np.sin(2 * math.pi * self.pitch * tt)


class FT8:
    """Mehrere 8-FSK-Signale (6,25 Hz Abstand, 0,16 s pro Symbol), 12,6 s Senden pro 15-s-Zyklus."""

    def __init__(self, rng, fs=FS):
        self.rng, self.fs = rng, fs
        self.t = 0.0
        self.sigs = []
        self._new_cycle()

    def _new_cycle(self):
        r = self.rng
        k = int(r.integers(4, 8))
        self.sigs = [{"f": float(r.uniform(300, 2700)), "a": 10 ** (r.uniform(-34, -14) / 20),
                      "sym": r.integers(0, 8, 79), "ph": 0.0} for _ in range(k)]

    def block(self, n):
        fs = self.fs
        tt = self.t + np.arange(n) / fs
        cyc = tt % 15.0
        if (self.t % 15.0) > cyc[-1]:
            self._new_cycle()
        out = np.zeros(n)
        active = (cyc > 0.5) & (cyc < 13.1)
        if active.any():
            si = np.clip(((cyc - 0.5) / 0.16).astype(int), 0, 78)
            for s in self.sigs:
                f = s["f"] + 6.25 * s["sym"][si]
                ph = s["ph"] + np.cumsum(f / fs)
                s["ph"] = float(ph[-1] % 1.0)
                out += s["a"] * np.sin(2 * math.pi * ph)
            out *= active
        self.t += n / fs
        return out


class ShackSim:
    def __init__(self, fs=FS, seed=1):
        rng = np.random.default_rng(seed)
        self.fs = fs
        self.t = 0.0
        self.v1 = Voice(rng, 112, fs)
        self.v4 = Voice(np.random.default_rng(seed + 7), 165, fs)
        self.cw = CW(rng, fs=fs)
        self.ft8 = FT8(rng, fs)
        self.noise = [Noise(rng, 200, 3000, -52, fs), Noise(rng, 300, 1100, -50, fs),
                      Noise(rng, 100, 3200, -42, fs), Noise(rng, 200, 3000, -50, fs)]

    def block(self, n):
        tt = self.t + np.arange(n) / self.fs
        self.t += n / self.fs
        x = np.zeros((n, NCH))
        x[:, 0] = 0.45 * self.v1.block(n) + self.noise[0].block(n)
        x[:, 1] = 0.12 * self.cw.block(n) + self.noise[1].block(n)
        x[:, 2] = self.ft8.block(n) + self.noise[2].block(n)
        carrier = 0.05 * (np.sin(2 * math.pi * 0.05 * tt) > -0.3) * np.sin(2 * math.pi * 1450 * tt)
        x[:, 3] = 0.15 * self.v4.block(n) + carrier + self.noise[3].block(n)
        return x.astype(np.float32)
