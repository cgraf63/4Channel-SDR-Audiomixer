"""4-Kanal-Empfangsmixer: pro Kanal Bandpass -> Notch -> AGC -> Fader/Pan,
danach Summe, Master-Limiter und Verteilung auf Lautsprecher und Kopfhörer.

Blockweise Verarbeitung mit numpy/scipy. Alle Verstärkungen (Trim, AGC,
Fader, Mute/Solo, Pan, TX-Stummschaltung) werden pro Block bestimmt und
innerhalb des Blocks linear interpoliert, damit nichts klickt. Der Limiter
arbeitet mit einem Block Vorschau (Lookahead) und hält die Decke sicher.
"""
import copy
import logging
import math
import time

import numpy as np
from scipy.signal import sosfilt

FS = 48000
NCH = 4
CEIL_DB = -1.0
SPEC_FMAX = 4000
SPEC_BINS = 256
FFT_N = 2048
VOL_OFF = -60.0          # Fader ganz unten = aus

# Voreinstellungen pro Betriebsart: Bandpass und AGC-Geschwindigkeit
MODES = {
    "ssb":  {"label": "SSB",  "bp": {"on": True, "lo": 250, "hi": 2800}, "agc": {"speed": "slow"}},
    "cw":   {"label": "CW",   "bp": {"on": True, "lo": 450, "hi": 950},  "agc": {"speed": "fast"}},
    "digi": {"label": "DIGI", "bp": {"on": True, "lo": 100, "hi": 3200}, "agc": {"speed": "slow"}},
}
AGC_SPEED = {"fast": (0.15, 30.0), "slow": (0.8, 8.0)}   # Haltezeit s, Rücklauf dB/s
COLORS = ("lime", "petrol", "orange", "pink")
# Stummschalten beim Senden: nie, wenn das eigene Funkgerät sendet, wenn irgendeines sendet
TXMUTE = ("off", "own", "any")
TX_TIMEOUT = 10.0      # s ohne Bestätigung -> Sendezustand verfällt (Absturz des Melders)              # Farben der Kanalzüge in der Oberfläche
MAX_SRC_IN = 32


def _channel(name, pan, mode, color, src_in):
    ch = {"name": name, "color": color, "src": {"dev": "", "in": src_in}, "trim": 0.0, "vol": -6.0, "pan": pan, "mute": False, "solo": False, "txmute": "any",
          "mode": mode,
          "bp": {"on": True, "lo": 250, "hi": 2800},
          "notch": {"on": False, "f": 1000, "q": 12},
          "agc": {"on": True, "target": -16, "maxgain": 20, "thr": -60, "speed": "slow"}}
    ch["bp"].update(MODES[mode]["bp"])
    ch["agc"].update(MODES[mode]["agc"])
    return ch


DEFAULT_STATE = {
    "master": {"spk": -6.0, "spk_on": True, "phones": -10.0, "phones_on": True, "mono": False, "mute": False},
    "ch": [_channel("FTDX10", -0.6, "ssb", "lime", 1), _channel("RGO ONE", -0.2, "cw", "orange", 2),
           _channel("FTX-1", 0.2, "digi", "pink", 3), _channel("QMX+", 0.6, "ssb", "petrol", 4)],
}

RANGES = {
    "master": {"spk": (VOL_OFF, 0), "phones": (VOL_OFF, 0)},
    "ch": {"trim": (-20, 20), "vol": (VOL_OFF, 10), "pan": (-1, 1)},
    "bp": {"lo": (50, 3000), "hi": (300, 4000)},
    "notch": {"f": (100, 3900), "q": (1, 40)},
    "agc": {"target": (-30, -3), "maxgain": (0, 40), "thr": (-90, -20)},
}
BOOLS = {"master": ("spk_on", "phones_on", "mono", "mute"), "ch": ("mute", "solo"),
         "bp": ("on",), "notch": ("on",), "agc": ("on",)}
BP_MIN_WIDTH = 100


def _clamp(v, lo, hi):
    v = float(v)
    if not math.isfinite(v):
        raise ValueError("kein Zahlenwert")
    return max(lo, min(hi, v))


def _fix_bp(bp, moved="lo"):
    """Untere Grenze bleibt mindestens BP_MIN_WIDTH unter der oberen."""
    if bp["hi"] - bp["lo"] < BP_MIN_WIDTH:
        if moved == "lo":
            bp["lo"] = max(RANGES["bp"]["lo"][0], bp["hi"] - BP_MIN_WIDTH)
        else:
            bp["hi"] = min(RANGES["bp"]["hi"][1], bp["lo"] + BP_MIN_WIDTH)
        if bp["hi"] - bp["lo"] < BP_MIN_WIDTH:
            bp["lo"] = bp["hi"] - BP_MIN_WIDTH


def _merge(dst, src, group):
    if not isinstance(src, dict):
        return
    for k in BOOLS.get(group, ()):
        if k in src:
            dst[k] = bool(src[k])
    for k, (lo, hi) in RANGES.get(group, {}).items():
        if k in src:
            try:
                dst[k] = _clamp(src[k], lo, hi)
            except (TypeError, ValueError):
                pass


def sanitize_state(s):
    """Fehlende Werte mit Defaults auffüllen und alles auf gültige Bereiche begrenzen."""
    out = copy.deepcopy(DEFAULT_STATE)
    if not isinstance(s, dict):
        return out
    _merge(out["master"], s.get("master"), "master")
    chs = s.get("ch")
    if isinstance(chs, list):
        for dst, src in zip(out["ch"], chs):
            if not isinstance(src, dict):
                continue
            _merge(dst, src, "ch")
            if isinstance(src.get("name"), str):
                dst["name"] = clean_name(src["name"]) or dst["name"]
            if src.get("mode") in MODES:
                dst["mode"] = src["mode"]
            if "txmute" in src:
                try:
                    dst["txmute"] = parse_txmute(src["txmute"])
                except ValueError:
                    pass
            if src.get("color") in COLORS:
                dst["color"] = src["color"]
            sr = src.get("src")
            if isinstance(sr, dict):
                if isinstance(sr.get("dev"), str):
                    dst["src"]["dev"] = clean_dev(sr["dev"])
                try:
                    dst["src"]["in"] = int(_clamp(sr.get("in", dst["src"]["in"]), 1, MAX_SRC_IN))
                except (TypeError, ValueError):
                    pass
            for g in ("bp", "notch", "agc"):
                _merge(dst[g], src.get(g), g)
            if (src.get("agc") or {}).get("speed") in AGC_SPEED:
                dst["agc"]["speed"] = src["agc"]["speed"]
            _fix_bp(dst["bp"])
    return out


def clean_name(v):
    return "".join(c for c in str(v) if c.isprintable())[:12].strip()


def parse_txmute(v):
    """'off'/'own'/'any'; ältere Zustände speicherten true/false."""
    if v is True:
        return "own"
    if v is False:
        return "off"
    if v in TXMUTE:
        return v
    raise ValueError(f"TX-Mute: {v}")


def clean_dev(v):
    """Gerätename einer Quelle; leer = das Haupt-Interface (UMC404HD)."""
    return "".join(c for c in str(v) if c.isprintable())[:80].strip()


def src_signature(state):
    """Ändert sich, sobald eine Quelle umgestellt wird (dann Geräte neu öffnen)."""
    return tuple((c["src"]["dev"], c["src"]["in"]) for c in state["ch"])


def apply_mode(ch, mode):
    if mode not in MODES:
        raise ValueError(f"unbekannte Betriebsart: {mode}")
    ch["mode"] = mode
    ch["bp"].update(MODES[mode]["bp"])
    ch["agc"].update(MODES[mode]["agc"])


def apply_set(state, path, value):
    """Einen Parameter per Pfad setzen ('master.spk', 'ch.2.vol', 'ch.0.bp.lo', 'ch.1.mode').
    Gibt den tatsächlich gesetzten Wert zurück oder wirft ValueError."""
    p = str(path).split(".")
    if len(p) == 2 and p[0] == "master":
        m = state["master"]
        if p[1] in BOOLS["master"]:
            m[p[1]] = bool(value)
        elif p[1] in RANGES["master"]:
            m[p[1]] = _clamp(value, *RANGES["master"][p[1]])
        else:
            raise ValueError(f"unbekannter Pfad: {path}")
        return m[p[1]]
    if len(p) < 3 or p[0] != "ch" or not p[1].isdigit() or not 0 <= int(p[1]) < NCH:
        raise ValueError(f"unbekannter Pfad: {path}")
    ch = state["ch"][int(p[1])]
    k = p[2:]
    if len(k) == 1:
        k = k[0]
        if k in BOOLS["ch"]:
            ch[k] = bool(value)
        elif k in RANGES["ch"]:
            ch[k] = _clamp(value, *RANGES["ch"][k])
        elif k == "name":
            ch[k] = clean_name(value) or ch[k]
        elif k == "mode":
            apply_mode(ch, value)
        elif k == "txmute":
            ch[k] = parse_txmute(value)
        elif k == "color":
            if value not in COLORS:
                raise ValueError(f"unbekannte Farbe: {value}")
            ch[k] = value
        else:
            raise ValueError(f"unbekannter Pfad: {path}")
        return ch[k]
    if len(k) == 2 and k[0] == "src":
        if k[1] == "dev":
            if not isinstance(value, str):
                raise ValueError("Gerätename erwartet")
            ch["src"]["dev"] = clean_dev(value)
        elif k[1] == "in":
            ch["src"]["in"] = int(_clamp(value, 1, MAX_SRC_IN))
        else:
            raise ValueError(f"unbekannter Pfad: {path}")
        return ch["src"][k[1]]
    if len(k) == 2 and k[0] in ("bp", "notch", "agc"):
        g, key = k
        d = ch[g]
        if key in BOOLS[g]:
            d[key] = bool(value)
        elif key in RANGES[g]:
            d[key] = _clamp(value, *RANGES[g][key])
            if g == "bp":
                _fix_bp(d, key)
        elif g == "agc" and key == "speed" and value in AGC_SPEED:
            d[key] = value
        else:
            raise ValueError(f"unbekannter Pfad: {path}")
        return d[key]
    raise ValueError(f"unbekannter Pfad: {path}")


def biquad(kind, f, q, g=0.0, fs=FS):
    """RBJ-Biquad als normierte SOS-Zeile [b0 b1 b2 1 a1 a2]."""
    f = min(f, fs * 0.45)
    w0 = 2 * math.pi * f / fs
    c, al = math.cos(w0), math.sin(w0) / (2 * q)
    if kind == "peak":
        A = 10 ** (g / 40)
        b = [1 + al * A, -2 * c, 1 - al * A]
        a = [1 + al / A, -2 * c, 1 - al / A]
    elif kind == "hp":
        b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
        a = [1 + al, -2 * c, 1 - al]
    elif kind == "lp":
        b = [(1 - c) / 2, 1 - c, (1 - c) / 2]
        a = [1 + al, -2 * c, 1 - al]
    elif kind == "bp":  # konstante 0-dB-Spitze
        b = [al, 0.0, -al]
        a = [1 + al, -2 * c, 1 - al]
    elif kind == "notch":
        b = [1.0, -2 * c, 1.0]
        a = [1 + al, -2 * c, 1 - al]
    else:
        raise ValueError(kind)
    return [b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0]]


IDENT = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
# Butterworth 8. Ordnung als vier Biquads (Q-Werte), 48 dB/Okt je Flanke
BW_Q = tuple(1 / (2 * math.cos((2 * k + 1) * math.pi / 16)) for k in range(4))
N_SOS = 2 * len(BW_Q) + 1


def channel_sos(ch, fs=FS):
    """Bandpass (HP + LP, je 48 dB/Okt) und Notch. Ausgeschaltete Stufen sind
    Durchgangszeilen, damit die Filterzustände ihre Form behalten."""
    rows = []
    bp = ch["bp"]
    for kind, f in (("hp", bp["lo"]), ("lp", bp["hi"])):
        rows += [biquad(kind, f, q, fs=fs) if bp["on"] else IDENT for q in BW_Q]
    n = ch["notch"]
    rows.append(biquad("notch", n["f"], n["q"], fs=fs) if n["on"] else IDENT)
    return np.array(rows, dtype=np.float64)


def pan_gains(pan):
    """Konstante Leistung: Mitte je −3 dB, ganz links/rechts 0 dB."""
    a = (float(pan) + 1.0) * math.pi / 4
    return math.cos(a), math.sin(a)


def _db(x):
    return 20.0 * math.log10(max(float(x), 1e-9))


def _lin(d):
    return 10.0 ** (d / 20.0)


def _coef(n, ms, fs):
    return 1.0 - math.exp(-n / max(fs * ms / 1000.0, 1e-6))


class Mixer:
    def __init__(self, state=None, fs=FS, n_out=4):
        self.fs = fs
        self.n_out = n_out
        self.state = sanitize_state(state or DEFAULT_STATE)
        self._dirty = True
        self.st = None
        self.sos = [None] * NCH
        self.zi = [np.zeros((N_SOS, 2)) for _ in range(NCH)]
        self.agc = np.zeros(NCH)              # aktuelle AGC-Verstärkung in dB
        self.hang = np.zeros(NCH)             # Haltezeit bis (Samples)
        self.gl = np.zeros(NCH)               # letzte Verstärkung links/rechts (linear)
        self.gr = np.zeros(NCH)
        self.g_spk = 0.0
        self.g_ph = 0.0
        self.tx = [False] * NCH               # Sendezustand je Funkgerät (vom Shack-Server per CAT)
        self.tx_time = [0.0] * NCH            # letzte Bestätigung (time.monotonic)
        self.tx_timeout = TX_TIMEOUT
        self.t = 0
        self.g_lim = 1.0
        self.need_prev = 1.0
        self.delay = None
        self.ceil = _lin(CEIL_DB)
        self.xruns = 0
        self._ring_n = FFT_N * 2
        self.ring_pre = np.zeros((NCH, self._ring_n))
        self.ring_post = np.zeros((NCH, self._ring_n))
        self.ring_pos = 0
        self._reset_meters()
        self._win = np.hanning(FFT_N)
        self._win_norm = 2.0 / self._win.sum()
        self._fft_f = np.fft.rfftfreq(FFT_N, 1.0 / fs)
        self._spec_f = (np.arange(SPEC_BINS) + 0.5) * SPEC_FMAX / SPEC_BINS

    # -- Parameter ---------------------------------------------------------
    def set_state(self, state):
        self.state = sanitize_state(state)
        self._dirty = True

    def set_tx(self, ch, on, now=None):
        """Sendezustand melden. 'An' muss spätestens alle tx_timeout Sekunden
        bestätigt werden, sonst verfällt er (Melder abgestürzt, Netz weg)."""
        self.tx[ch] = bool(on)
        self.tx_time[ch] = time.monotonic() if now is None else now

    def expire_tx(self, now=None):
        """Abgelaufene Sendezustände zurücksetzen. Gibt True zurück, wenn sich etwas geändert hat."""
        now = time.monotonic() if now is None else now
        changed = False
        for i in range(NCH):
            if self.tx[i] and now - self.tx_time[i] > self.tx_timeout:
                self.tx[i] = False
                changed = True
                logging.getLogger("audiomix").warning(
                    "TX %d: keine Bestätigung seit %.0f s - Stummschaltung aufgehoben", i + 1, self.tx_timeout)
        return changed

    def _prepare(self):
        self._dirty = False
        st = copy.deepcopy(self.state)
        for c in range(NCH):
            self.sos[c] = channel_sos(st["ch"][c], self.fs)
        self.st = st

    def audible(self, st=None):
        """Welche Kanäle hört man (Mute, Solo, Senden)?"""
        st = st or self.st or self.state
        chs = st["ch"]
        solo = any(c["solo"] for c in chs)
        any_tx = any(self.tx)
        out = []
        for i, c in enumerate(chs):
            on = c["solo"] if solo else not c["mute"]
            if (c["txmute"] == "own" and self.tx[i]) or (c["txmute"] == "any" and any_tx):
                on = False
            out.append(on)
        return out

    # -- Verarbeitung --------------------------------------------------------
    def process(self, x):
        """x: (n, 4) Eingänge. Rückgabe: (n, n_out) float32, Kanäle 1/2 Lautsprecher, 3/4 Kopfhörer."""
        x = np.asarray(x, dtype=np.float64)
        if x.ndim == 1:
            x = x[:, None]
        n = x.shape[0]
        if x.shape[1] < NCH:
            x = np.pad(x, ((0, 0), (0, NCH - x.shape[1])))
        if self._dirty or self.st is None:
            self._prepare()
        if any(self.tx):
            self.expire_tx()
        st, fs = self.st, self.fs
        aud = self.audible(st)
        L = np.zeros(n)
        R = np.zeros(n)
        m = self._m
        for c in range(NCH):
            C = st["ch"][c]
            xc = x[:, c]
            m["in"][c] = max(m["in"][c], float(np.max(np.abs(xc))) if n else 0.0)
            trim = _lin(C["trim"])
            y, self.zi[c] = sosfilt(self.sos[c], xc, zi=self.zi[c])
            y *= trim
            self._ring_write(self.ring_pre[c], xc * trim)
            self._ring_write(self.ring_post[c], y)

            # AGC: Spitzenwert-Detektor nach dem Filter, schnelles Absenken,
            # Haltezeit, danach Anstieg mit fester Rate. Unter der Schwelle
            # (Rauschen, Pausen) bleibt die Verstärkung stehen.
            A = C["agc"]
            g = self.agc[c]
            if A["on"]:
                lvl = _db(np.max(np.abs(y))) if n else -180.0
                hold_s, rate = AGC_SPEED[A["speed"]]
                if lvl > A["thr"]:
                    want = min(A["maxgain"], max(-20.0, A["target"] - lvl))
                    if want < g:
                        g += (want - g) * _coef(n, 2.0, fs)
                        self.hang[c] = self.t + hold_s * fs
                    elif self.t > self.hang[c]:
                        g = min(want, g + rate * n / fs)
                g = min(g, A["maxgain"])
            else:
                g += (0.0 - g) * _coef(n, 50.0, fs)
            self.agc[c] = g

            on = aud[c] and C["vol"] > VOL_OFF
            tot = _lin(g + C["vol"]) if on else 0.0
            pl, pr = pan_gains(C["pan"])
            nl, nr = tot * pl, tot * pr
            if self.gl[c] or nl:
                L += y * np.linspace(self.gl[c], nl, n)
            if self.gr[c] or nr:
                R += y * np.linspace(self.gr[c], nr, n)
            m["out"][c] = max(m["out"][c], (float(np.max(np.abs(y))) if n else 0.0) * max(nl, nr))
            self.gl[c], self.gr[c] = nl, nr
            m["agc"][c] = g

        M = st["master"]
        if M["mono"]:
            L = R = 0.5 * (L + R)

        # Limiter mit 1 Block Lookahead auf der Summe (gemeinsam für L und R)
        cur = np.stack([L, R])
        if self.delay is None or self.delay.shape[1] != n:
            self.delay = np.zeros((2, n))
        pk = float(np.max(np.abs(cur))) if n else 0.0
        need = 1.0 if pk <= self.ceil else self.ceil / pk
        rel = self.g_lim + (1.0 - self.g_lim) * _coef(n, 50.0, fs)
        g_t = min(need, self.need_prev, rel)
        ramp = np.linspace(self.g_lim, g_t, n)
        mix = self.delay * ramp
        lim_db = -_db(min(self.g_lim, g_t))
        self.g_lim, self.need_prev = g_t, need
        self.delay = cur
        np.clip(mix, -self.ceil, self.ceil, out=mix)

        # Ausgänge: Lautsprecher (1/2) und Kopfhörer (3/4), Pegel ≤ 0 dB
        live = not M["mute"]
        sp = _lin(M["spk"]) if (live and M["spk_on"] and M["spk"] > VOL_OFF) else 0.0
        ph = _lin(M["phones"]) if (live and M["phones_on"] and M["phones"] > VOL_OFF) else 0.0
        out = np.zeros((n, self.n_out))
        rs = np.linspace(self.g_spk, sp, n)
        out[:, 0] = mix[0] * rs
        if self.n_out > 1:
            out[:, 1] = mix[1] * rs
        if self.n_out > 2:
            rp = np.linspace(self.g_ph, ph, n)
            out[:, 2] = mix[0] * rp
            if self.n_out > 3:
                out[:, 3] = mix[1] * rp
        self.g_spk, self.g_ph = sp, ph

        self.t += n
        self.ring_pos = (self.ring_pos + n) % self._ring_n
        m["L"] = max(m["L"], float(np.max(np.abs(mix[0]))) if n else 0.0)
        m["R"] = max(m["R"], float(np.max(np.abs(mix[1]))) if n else 0.0)
        m["limit"] = max(m["limit"], lim_db)
        return out.astype(np.float32)

    # -- Meter & Spektrum ----------------------------------------------------
    def _reset_meters(self):
        self._m = {"in": [0.0] * NCH, "out": [0.0] * NCH, "agc": [0.0] * NCH, "L": 0.0, "R": 0.0, "limit": 0.0}

    def read_meters(self):
        m = self._m
        self._reset_meters()
        return {
            "type": "meters",
            "in": [round(_db(v), 1) for v in m["in"]],
            "out": [round(_db(v), 1) for v in m["out"]],
            "agc": [round(v, 1) for v in m["agc"]],
            "L": round(_db(m["L"]), 1), "R": round(_db(m["R"]), 1),
            "limit": m["limit"] > 0.1, "tx": list(self.tx), "xruns": self.xruns,
        }

    def _ring_write(self, ring, x):
        """Schreibt ab ring_pos; die Position rückt am Blockende für alle Puffer gemeinsam vor."""
        x = x[-self._ring_n:]
        idx = (self.ring_pos + np.arange(len(x))) % self._ring_n
        ring[idx] = x

    def _spec(self, rings):
        idx = (self.ring_pos - FFT_N + np.arange(FFT_N)) % self._ring_n
        sig = rings[:, idx]
        mag = np.abs(np.fft.rfft(sig * self._win, axis=1)) * self._win_norm
        dbv = 20 * np.log10(np.maximum(mag, 1e-7))
        return [np.round(np.interp(self._spec_f, self._fft_f, row)).astype(int).tolist() for row in dbv]

    def spectrum(self):
        """Spektren aller Kanäle vor und nach dem Filter (ganze dB, Bins linear 0..4 kHz)."""
        return {"type": "spectrum", "pre": self._spec(self.ring_pre), "post": self._spec(self.ring_post)}
