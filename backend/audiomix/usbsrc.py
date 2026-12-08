"""Zusätzliche Audioquellen (USB-Funkgeräte) mit eigenem Takt.

Ein USB-Funkgerät läuft mit seinem eigenen Quarz. 48 kHz beim Funkgerät
sind nicht genau 48 kHz beim UMC404HD: Die Abweichung beträgt typisch
einige 10 ppm, also ein paar Samples pro Sekunde. Ohne Ausgleich läuft
der Puffer leer oder über und es knackt alle paar Sekunden.

SourceRing nimmt die Blöcke des Funkgeräts entgegen (eigener Callback)
und gibt sie im Takt des Haupt-Interfaces wieder aus. Ein Regler hält den
Füllstand nahe am Ziel, indem er das Lesetempo um bis zu ±0,5 % anpasst
(lineare Interpolation). Bei Sprache, CW und Digitalsignalen ist das nicht
hörbar; die Tonhöhe ändert sich um weniger als 1 Cent.
"""
import threading

import numpy as np

MAX_RATIO_DEV = 0.005      # höchstens ±0,5 % Tempoänderung
KP = 2e-6                  # Regelverstärkung pro Sample Abweichung
SMOOTH = 0.02              # Glättung des Füllstands pro Lesevorgang


class SourceRing:
    def __init__(self, channels, block, fs=48000, seconds=1.0):
        self.ch = channels
        self.n = int(fs * seconds)
        self.buf = np.zeros((self.n, channels), dtype=np.float32)
        self.w = 0                  # geschriebene Samples insgesamt
        self.r = 0.0                # Leseposition (fraktional, insgesamt)
        self.target = max(3 * block, 512)
        self.fill_avg = None
        self.ratio = 1.0
        self.primed = False
        self.underruns = 0
        self.overruns = 0
        self.lock = threading.Lock()

    # -- Seite des Funkgeräts (eigener Audio-Thread) -------------------------
    def write(self, data):
        data = np.asarray(data, dtype=np.float32)
        if data.ndim == 1:
            data = data[:, None]
        k = len(data)
        if k == 0:
            return
        if k > self.n:
            data = data[-self.n:]
            k = self.n
        with self.lock:
            idx = (self.w + np.arange(k)) % self.n
            self.buf[idx, :data.shape[1]] = data[:, :self.ch]
            self.w += k
            if self.w - self.r > self.n - 2:          # Leser zu langsam: auf Ziel zurück
                self.r = float(self.w - self.target)
                self.fill_avg = None
                self.overruns += 1

    # -- Seite des Haupt-Interfaces -----------------------------------------
    def fill(self):
        return self.w - self.r

    def read(self, frames):
        """Liefert (frames, channels). Vor dem ersten Füllen und bei Leerlauf Stille."""
        out = np.zeros((frames, self.ch), dtype=np.float32)
        with self.lock:
            fill = self.w - self.r
            if not self.primed:
                if fill < self.target:
                    return out
                self.primed = True
                self.fill_avg = None
            if self.fill_avg is None:
                self.fill_avg = fill
            self.fill_avg += (fill - self.fill_avg) * SMOOTH
            err = self.fill_avg - self.target
            self.ratio = 1.0 + max(-MAX_RATIO_DEV, min(MAX_RATIO_DEV, KP * err))
            pos = self.r + self.ratio * np.arange(frames)
            if pos[-1] + 1 >= self.w:                  # leer gelaufen: neu anlaufen
                self.underruns += 1
                self.primed = False
                self.r = float(self.w)
                return out
            i0 = np.floor(pos).astype(np.int64)
            fr = (pos - i0)[:, None].astype(np.float32)
            a = self.buf[i0 % self.n]
            b = self.buf[(i0 + 1) % self.n]
            out[:] = a + (b - a) * fr
            self.r += self.ratio * frames
        return out
