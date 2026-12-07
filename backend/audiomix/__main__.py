"""Start:  python3 -m audiomix [--device UMC404] [--simulate] ...

Ohne --simulate wird die Soundkarte per sounddevice/PortAudio geöffnet:
4 Eingänge -> Mixer -> Ausgänge 1/2 (Lautsprecher) und 3/4 (Kopfhörer).
"""
import argparse
import asyncio
import logging
import os
import threading
import time

import numpy as np

from .dsp import FS, NCH, Mixer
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


def find_device(sd, name):
    """Index des Audiogeräts oder None, wenn (noch) keines passt."""
    if name is None:
        return sd.default.device[0]
    if name.isdigit():
        return int(name)
    for i, d in enumerate(sd.query_devices()):
        if name.lower() in d["name"].lower() and d["max_input_channels"] > 0 and d["max_output_channels"] > 0:
            return i
    return None


class AudioManager:
    """Öffnet die Soundkarte und hält sie offen. Fehlt sie oder wird sie
    abgezogen, läuft die Weboberfläche weiter und es wird alle paar
    Sekunden neu gesucht."""

    def __init__(self, mixer, args, info):
        self.mixer, self.args, self.info = mixer, args, info
        self.stream = None
        self.last_cb = 0.0
        info.update({"mode": "nodevice", "device": f"kein Gerät '{args.device}'", "fs": FS, "block": args.block,
                     "outputs": []})

    def _open(self, sd):
        sd._terminate()          # Geräteliste neu einlesen (USB-Gerät neu eingesteckt)
        sd._initialize()
        dev = find_device(sd, self.args.device)
        if dev is None:
            return False
        dinfo = sd.query_devices(dev)
        max_in, max_out = int(dinfo["max_input_channels"]), int(dinfo["max_output_channels"])
        inputs = [c if c <= max_in else 0 for c in self.args.inputs]
        for k, c in enumerate(self.args.inputs):
            if c > max_in:
                log.warning("%s hat nur %d Eingänge, Kanal %d (Eingang %d) bleibt still", dinfo["name"], max_in, k + 1, c)
        in_ch = max([c for c in inputs] + [1])
        # Ausgänge: [L, R] Lautsprecher, [L, R] Kopfhörer; 0 oder zu hoch = nicht belegt
        outmap = [c if 0 < c <= max_out else 0 for c in self.args.speaker + self.args.phones]
        out_ch = max(outmap + [min(2, max_out)])
        cols_in = [c - 1 for c in inputs]
        mixer = self.mixer

        def cb(indata, outdata, frames, t, status):
            self.last_cb = time.monotonic()
            if status:
                mixer.xruns += 1
            try:
                x = np.zeros((frames, NCH), dtype=np.float32)
                for k, c in enumerate(cols_in):
                    if c >= 0:
                        x[:, k] = indata[:, c]
                y = mixer.process(x)
                outdata.fill(0)
                for k, c in enumerate(outmap):
                    if c:
                        outdata[:, c - 1] += y[:, k]
            except Exception:
                log.exception("Fehler in der Audio-Verarbeitung")
                outdata.fill(0)

        self.last_cb = time.monotonic()
        st = sd.Stream(samplerate=FS, blocksize=self.args.block, device=(dev, dev), channels=(in_ch, out_ch),
                       dtype="float32", latency="low", callback=cb)
        st.start()
        self.stream = st
        lat = st.latency
        log.info("Audio: %s, %d Hz, Block %d, Eingänge %s, Ausgänge %s, Latenz in/out %.1f/%.1f ms", dinfo["name"],
                 FS, self.args.block, inputs, outmap, lat[0] * 1000, lat[1] * 1000)
        self.info.update({"mode": "audio", "device": dinfo["name"],
                          "outputs": ["spk"] * bool(outmap[0] or outmap[1]) + ["phones"] * bool(outmap[2] or outmap[3])})
        return True

    def _close(self):
        if self.stream is not None:
            try:
                self.stream.abort()
                self.stream.close()
            except Exception:
                pass
        self.stream = None

    def run(self):
        try:
            import sounddevice as sd
        except Exception as e:  # PortAudio fehlt
            log.error("sounddevice/PortAudio nicht verfügbar: %s", e)
            self.info.update({"mode": "nodevice", "device": "PortAudio fehlt"})
            return
        warned = False
        while True:
            if self.stream is None:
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
                    self.info.update({"mode": "nodevice", "device": f"kein Gerät '{self.args.device}'"})
            elif not self.stream.active or time.monotonic() - self.last_cb > 3.0:
                log.warning("Audiogerät weg oder hängt - wird neu geöffnet")
                self._close()
                self.info.update({"mode": "nodevice", "device": f"kein Gerät '{self.args.device}'"})
                continue
            time.sleep(5 if self.stream is None else 1)

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="audio").start()
        return self

    def stop(self):
        self._close()


def start_sim(mixer, args):
    from .simsource import ShackSim
    sim = ShackSim()

    def run():
        n, nxt = args.block, time.perf_counter()
        while True:
            mixer.process(sim.block(n))
            nxt += n / FS
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            elif d < -0.5:
                nxt = time.perf_counter()
    threading.Thread(target=run, daemon=True).start()
    log.info("Simulation aktiv (keine Soundkarte)")
    return None, {"mode": "sim", "device": "Simulation", "fs": FS, "block": args.block, "outputs": ["spk", "phones"]}


def main():
    ap = argparse.ArgumentParser(prog="audiomix", description="Shack-Audio-Mixer (4 Empfänger) für den Raspberry Pi")
    ap.add_argument("--device", default="UMC404", help="Name (Teil) oder Nummer des Audiogeräts")
    ap.add_argument("--inputs", type=lambda s: parse_list(s, NCH), default=[1, 2, 3, 4],
                    help="Eingänge der Kanäle 1-4 am Interface, z. B. 1,2,3,4 (0 = keiner)")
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
    if args.simulate:
        stream, info = start_sim(mixer, args)
    else:
        info = {}
        stream = AudioManager(mixer, args, info).start()
    app = App(mixer, store, args.web, info)
    try:
        asyncio.run(app.serve(args.host, args.port))
    except KeyboardInterrupt:
        pass
    finally:
        store.save()
        if stream is not None:
            stream.stop()


if __name__ == "__main__":
    main()
