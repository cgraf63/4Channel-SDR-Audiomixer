"""Start:  python3 -m audiomix [--device UMC404] [--simulate] ...

Ohne --simulate wird die Soundkarte per sounddevice/PortAudio geöffnet:
4 Eingänge -> Mixer -> Ausgänge 1/2 (Lautsprecher) und 3/4 (Kopfhörer).
"""
import argparse
import asyncio
import re
import logging
import os
import threading
import time

import numpy as np

from .dsp import FS, NCH, Mixer, src_signature
from .server import App, Store

log = logging.getLogger("audiomix")
HERE = os.path.dirname(os.path.abspath(__file__))


def auto_block():
    try:
        with open("/proc/device-tree/model") as f:
            model = f.read()
    except OSError:
        return 256
    # Empfangsaudio: einige ms Latenz stören nicht, dafür viel Reserve gegen Aussetzer
    return 256 if ("Pi 4" in model or "Pi 5" in model or "Pi 500" in model or "Compute Module 4" in model
                   or "Compute Module 5" in model) else 512


def parse_list(s, n=None):
    """'1,2,3,4' -> [1, 2, 3, 4]; 0 = nicht belegt."""
    vals = [int(v) for v in str(s).replace(" ", "").split(",") if v != ""]
    if n is not None and len(vals) != n:
        raise argparse.ArgumentTypeError(f"{n} Werte erwartet: {s}")
    if any(v < 0 for v in vals):
        raise argparse.ArgumentTypeError(f"Kanalnummern ab 1 (0 = keiner): {s}")
    return vals


def dev_name(d):
    """Gerätename ohne ALSA-Nummer '(hw:3,0)': die ändert sich je nach Einsteck-Reihenfolge."""
    return re.sub(r"\s*\(hw:\d+,\d+\)\s*$", "", d["name"]).strip()


def find_device(sd, name, need_output=True):
    """Index des Audiogeräts oder None, wenn (noch) keines passt.
    Zuerst exakter Name, dann Namensteil."""
    if name is None:
        return sd.default.device[0]
    if name.isdigit():
        return int(name)
    devs = list(sd.query_devices())

    def ok(d):
        return d["max_input_channels"] > 0 and (d["max_output_channels"] > 0 or not need_output)
    for i, d in enumerate(devs):
        if (d["name"] == name or dev_name(d) == name) and ok(d):
            return i
    for i, d in enumerate(devs):
        if name.lower() in d["name"].lower() and ok(d):
            return i
    return None


class AudioManager:
    """Öffnet das Haupt-Interface (Takt und Ausgänge) und zusätzliche
    USB-Audioquellen und hält sie offen. Fehlt das Interface oder wird es
    abgezogen, läuft die Weboberfläche weiter und es wird alle paar
    Sekunden neu gesucht. Wird eine Quelle umgestellt, öffnet er alles neu."""

    def __init__(self, mixer, args, info):
        self.mixer, self.args, self.info = mixer, args, info
        self.stream = None
        self.extra = {}            # Gerätename -> (InputStream, SourceRing)
        self.sig = None
        self.reopen = False
        self.last_cb = 0.0
        info.update({"mode": "nodevice", "device": f"no device '{args.device}'", "fs": FS, "block": args.block,
                     "outputs": [], "main": None, "devices": [], "src_status": ["no interface"] * NCH, "rev": 0})

    def request_rescan(self):
        self.reopen = True

    def _set_info(self, **kw):
        self.info.update(kw)
        self.info["rev"] = self.info.get("rev", 0) + 1

    def _open(self, sd):
        from .usbsrc import SourceRing
        sd._terminate()          # Geräteliste neu einlesen (USB-Gerät neu eingesteckt)
        sd._initialize()
        state = self.mixer.state
        self.sig = src_signature(state)
        devlist = list(sd.query_devices())
        dev = find_device(sd, self.args.device)
        if dev is None:
            self._set_info(devices=[{"name": dev_name(d), "inputs": int(d["max_input_channels"])}
                                    for d in devlist if d["max_input_channels"] > 0],
                           main=None, src_status=["no interface"] * NCH)
            return False
        dinfo = devlist[dev]
        max_in, max_out = int(dinfo["max_input_channels"]), int(dinfo["max_output_channels"])
        srcs = [c["src"] for c in state["ch"]]
        status = [""] * NCH
        main_cols = [-1] * NCH
        for k, sr in enumerate(srcs):
            if sr["dev"] in ("", dinfo["name"], dev_name(dinfo)):
                if sr["in"] <= max_in:
                    main_cols[k] = sr["in"] - 1
                    status[k] = "ok"
                else:
                    status[k] = f"interface has only {max_in} inputs"
        in_ch = max([c + 1 for c in main_cols] + [1])

        # Zusätzliche Geräte (USB-Funkgeräte): eigener Stream, Ausgleich über SourceRing
        extra_cols = [None] * NCH
        for name in sorted({sr["dev"] for sr in srcs if sr["dev"] and sr["dev"] not in (dinfo["name"], dev_name(dinfo))}):
            idx = find_device(sd, name, need_output=False)
            users = [k for k, sr in enumerate(srcs) if sr["dev"] == name]
            if idx is None or idx == dev:
                for k in users:
                    status[k] = "device missing"
                continue
            di = devlist[idx]
            nin = int(di["max_input_channels"])
            want = min(nin, max(srcs[k]["in"] for k in users))
            ring = SourceRing(want, self.args.block, FS)

            def ecb(indata, frames, t, st, ring=ring):
                ring.write(indata)
            try:
                es = sd.InputStream(samplerate=FS, blocksize=self.args.block, device=idx, channels=want,
                                    dtype="float32", latency="low", callback=ecb)
                es.start()
            except Exception as e:
                log.warning("Quelle '%s' lässt sich nicht öffnen: %s", name, e)
                for k in users:
                    status[k] = "cannot be opened (48 kHz?)"
                continue
            self.extra[name] = (es, ring)
            log.info("Quelle: %s (%d Eingänge) für Kanal %s", di["name"], want, [k + 1 for k in users])
            for k in users:
                if srcs[k]["in"] <= want:
                    extra_cols[k] = (ring, srcs[k]["in"] - 1)
                    status[k] = "ok"
                else:
                    status[k] = f"device has only {nin} inputs"

        # Ausgänge: [L, R] Lautsprecher, [L, R] Kopfhörer; 0 oder zu hoch = nicht belegt
        outmap = [c if 0 < c <= max_out else 0 for c in self.args.speaker + self.args.phones]
        out_ch = max(outmap + [min(2, max_out)])
        mixer = self.mixer
        rings = [r for _, r in self.extra.values()]

        def cb(indata, outdata, frames, t, st):
            self.last_cb = time.monotonic()
            if st:
                mixer.xruns += 1
            try:
                x = np.zeros((frames, NCH), dtype=np.float32)
                for k, c in enumerate(main_cols):
                    if c >= 0:
                        x[:, k] = indata[:, c]
                got = {id(r): r.read(frames) for r in rings}
                for k, ec in enumerate(extra_cols):
                    if ec is not None:
                        x[:, k] = got[id(ec[0])][:, ec[1]]
                y = mixer.process(x)
                outdata.fill(0)
                for k, c in enumerate(outmap):
                    if c:
                        outdata[:, c - 1] += y[:, k]
            except Exception:
                log.exception("Fehler in der Audio-Verarbeitung")
                outdata.fill(0)

        self.last_cb = time.monotonic()
        stream = sd.Stream(samplerate=FS, blocksize=self.args.block, device=(dev, dev), channels=(in_ch, out_ch),
                           dtype="float32", latency="low", callback=cb)
        stream.start()
        self.stream = stream
        lat = stream.latency
        log.info("Audio: %s, %d Hz, Block %d, Eingänge %s, Ausgänge %s, Latenz in/out %.1f/%.1f ms", dinfo["name"],
                 FS, self.args.block, [c + 1 for c in main_cols], outmap, lat[0] * 1000, lat[1] * 1000)
        self._set_info(mode="audio", device=dev_name(dinfo),
                       outputs=["spk"] * bool(outmap[0] or outmap[1]) + ["phones"] * bool(outmap[2] or outmap[3]),
                       main={"name": dev_name(dinfo), "inputs": max_in},
                       devices=[{"name": dev_name(d), "inputs": int(d["max_input_channels"])}
                                for i, d in enumerate(devlist) if d["max_input_channels"] > 0 and i != dev],
                       src_status=status)
        return True

    def _close(self):
        for es, _ in self.extra.values():
            try:
                es.abort()
                es.close()
            except Exception:
                pass
        self.extra = {}
        if self.stream is not None:
            try:
                self.stream.abort()
                self.stream.close()
            except Exception:
                pass
        self.stream = None

    def _check_extra(self):
        """Abgezogene USB-Quelle: Kanal still, Haupt-Interface läuft weiter."""
        bad = [n for n, (es, _) in self.extra.items() if not es.active]
        if bad:
            st = list(self.info["src_status"])
            for k, c in enumerate(self.mixer.state["ch"]):
                if c["src"]["dev"] in bad and st[k] == "ok":
                    st[k] = "device disconnected (RESCAN)"
            if st != self.info["src_status"]:
                log.warning("Quelle getrennt: %s", bad)
                self._set_info(src_status=st)

    def run(self):
        try:
            import sounddevice as sd
        except Exception as e:  # PortAudio fehlt
            log.error("sounddevice/PortAudio nicht verfügbar: %s", e)
            self._set_info(mode="nodevice", device="PortAudio missing")
            return
        warned = False
        while True:
            if self.stream is None:
                self.reopen = False
                try:
                    ok = self._open(sd)
                except Exception as e:
                    ok = False
                    log.warning("Audiogerät lässt sich nicht öffnen: %s", e)
                    self._close()
                if ok:
                    warned = False
                elif not warned:
                    log.warning("Kein Audiogerät '%s' gefunden - Oberfläche läuft, suche alle 5 s weiter",
                                self.args.device)
                    warned = True
                    self._set_info(mode="nodevice", device=f"no device '{self.args.device}'")
            elif self.reopen or src_signature(self.mixer.state) != self.sig:
                log.info("Quellen geändert oder neu suchen - Geräte werden neu geöffnet")
                self._close()
                continue
            elif not self.stream.active or time.monotonic() - self.last_cb > 3.0:
                log.warning("Audiogerät weg oder hängt - wird neu geöffnet")
                self._close()
                self._set_info(mode="nodevice", device=f"no device '{self.args.device}'")
                continue
            else:
                self._check_extra()
            for _ in range(10 if self.stream is None else 4):
                time.sleep(0.25 if self.stream is not None else 0.5)
                if self.reopen:
                    break

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="audio").start()
        return self

    def stop(self):
        self._close()


class SimManager:
    """Simulation ohne Soundkarte. Alle Quellen gelten als vorhanden."""

    def __init__(self, mixer, args, info):
        from .simsource import ShackSim
        self.mixer, self.args, self.info, self.sim = mixer, args, info, ShackSim()
        info.update({"mode": "sim", "device": "simulation", "fs": FS, "block": args.block, "outputs": ["spk", "phones"],
                     "main": {"name": "UMC404HD (simulation)", "inputs": 4},
                     "devices": [{"name": "USB Audio CODEC (simulation)", "inputs": 2}],
                     "src_status": ["ok (simulation)"] * NCH, "rev": 1})

    def request_rescan(self):
        self.info["rev"] += 1

    def run(self):
        n, nxt = self.args.block, time.perf_counter()
        while True:
            self.mixer.process(self.sim.block(n))
            nxt += n / FS
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            elif d < -0.5:
                nxt = time.perf_counter()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        log.info("Simulation aktiv (keine Soundkarte)")
        return self

    def stop(self):
        pass


def main():
    ap = argparse.ArgumentParser(prog="audiomix", description="Shack-Audio-Mixer (4 Empfänger) für den Raspberry Pi")
    ap.add_argument("--device", default="UMC404", help="Haupt-Interface (Takt, Ausgänge): Name (Teil) oder Nummer. "
                    "Die Quelle jedes Kanals wird in der Oberfläche unter SETUP gewählt.")
    ap.add_argument("--speaker", type=lambda s: parse_list(s, 2), default=[1, 2],
                    help="Ausgänge L,R für die Lautsprecher (0,0 = keine)")
    ap.add_argument("--phones", type=lambda s: parse_list(s, 2), default=[3, 4],
                    help="Ausgänge L,R für den Kopfhörer (0,0 = keine)")
    ap.add_argument("--block", default="auto", help="Blockgrösse in Samples oder 'auto' (256 auf Pi 4/5, sonst 512)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--state", default=os.path.expanduser("~/.config/audiomix/state.json"))
    ap.add_argument("--web", default=os.environ.get("AUDIOMIX_WEB", os.path.join(HERE, "..", "..", "web")))
    ap.add_argument("--simulate", action="store_true", help="ohne Soundkarte mit synthetischen Funksignalen laufen")
    ap.add_argument("--remote", default="auto",
                    help="Remote-Pult über USB: 'auto' (sucht das ESP32-S3-Pult), 'off' oder Gerätepfad")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    args.block = auto_block() if str(args.block) == "auto" else int(args.block)

    if args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        return

    store = Store(args.state)
    mixer = Mixer(store.current)
    mixer.process(np.zeros((args.block, NCH), dtype=np.float32))  # Filter vorbereiten
    info = {}
    stream = (SimManager if args.simulate else AudioManager)(mixer, args, info).start()
    app = App(mixer, store, args.web, info, rescan=stream.request_rescan, remote=args.remote)
    try:
        asyncio.run(app.serve(args.host, args.port))
    except KeyboardInterrupt:
        pass
    finally:
        store.save()
        stream.stop()


if __name__ == "__main__":
    main()
