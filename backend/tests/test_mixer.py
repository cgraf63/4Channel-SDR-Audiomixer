"""Offline-Tests des Mixers.  Aufruf:  python3 -m tests.test_mixer  (im Ordner backend)"""
import copy
import math
import time

import numpy as np

from audiomix.dsp import (DEFAULT_STATE, FS, NCH, VOL_OFF, Mixer, apply_set, pan_gains, sanitize_state)
from audiomix.simsource import ShackSim
from audiomix.usbsrc import SourceRing

N = 256


def db(x):
    return 20 * math.log10(max(x, 1e-12))


def flat_state():
    """Alle Filter und AGC aus, Fader 0 dB, Pan Mitte."""
    s = copy.deepcopy(DEFAULT_STATE)
    for c in s["ch"]:
        c.update(vol=0.0, pan=0.0)
        c["bp"]["on"] = c["notch"]["on"] = c["agc"]["on"] = False
    s["master"].update(spk=0.0, phones=0.0)
    return s


def run(mix, x):
    return np.concatenate([mix.process(x[i:i + N]) for i in range(0, len(x) - N + 1, N)])


def tone(f, amp, secs=1.0, ch=0):
    t = np.arange(int(FS * secs)) / FS
    x = np.zeros((len(t), NCH))
    x[:, ch] = amp * np.sin(2 * math.pi * f * t)
    return x


def out_level(y, col=0):
    return db(np.max(np.abs(y[len(y) // 2:, col])))


def test_limiter_ceiling():
    s = flat_state()
    for c in s["ch"]:
        c["vol"] = 10.0
    m = Mixer(s)
    t = np.arange(FS) / FS
    x = np.stack([0.9 * np.sin(2 * math.pi * f * t) for f in (500, 700, 900, 1100)], axis=1)
    y = run(m, x)
    assert np.max(np.abs(y)) <= 10 ** (-1 / 20) + 1e-6, np.max(np.abs(y))
    assert np.isfinite(y).all()


def test_pan_law_and_outputs():
    s = flat_state()
    m = Mixer(s)
    y = run(m, tone(1000, 0.1))
    # Mitte: je -3 dB auf L und R, Kopfhörer = Lautsprecher bei gleichem Pegel
    for col in range(4):
        assert abs(out_level(y, col) - (db(0.1) - 3.01)) < 0.2, (col, out_level(y, col))
    s["ch"][0]["pan"] = -1.0
    m.set_state(s)
    y = run(m, tone(1000, 0.1))
    assert abs(out_level(y, 0) - db(0.1)) < 0.2 and out_level(y, 1) < -100
    assert abs(pan_gains(0)[0] - pan_gains(0)[1]) < 1e-12


def test_bandpass_cw():
    s = flat_state()
    apply_set(s, "ch.0.mode", "cw")
    m = Mixer(s)
    pas = out_level(run(m, tone(700, 0.1)))
    m = Mixer(s)
    stop = out_level(run(m, tone(2000, 0.1)))
    assert pas - (db(0.1) - 3) > -1.0, pas
    assert pas - stop > 40, (pas, stop)


def test_notch():
    s = flat_state()
    s["ch"][0]["notch"].update(on=True, f=1450, q=12)
    m = Mixer(s)
    y = run(m, tone(1450, 0.1, secs=2))
    assert out_level(y) < db(0.1) - 3 - 40, out_level(y)
    m = Mixer(s)
    y = run(m, tone(700, 0.1))
    assert abs(out_level(y) - (db(0.1) - 3)) < 0.5


def test_agc_levels_quiet_signal():
    s = flat_state()
    s["ch"][0]["agc"].update(on=True, target=-16, maxgain=30, thr=-70, speed="fast")
    s["ch"][0]["pan"] = -1.0
    m = Mixer(s)
    y = run(m, tone(1000, 10 ** (-40 / 20), secs=4))
    lvl = out_level(y)
    assert abs(lvl - (-16)) < 2.0, lvl
    # Lautes Signal wird abgesenkt
    m = Mixer(s)
    y = run(m, tone(1000, 10 ** (-3 / 20), secs=2))
    assert abs(out_level(y) - (-16)) < 2.0, out_level(y)


def test_agc_holds_below_threshold():
    s = flat_state()
    s["ch"][0]["agc"].update(on=True, thr=-60, maxgain=30)
    m = Mixer(s)
    run(m, tone(1000, 10 ** (-80 / 20), secs=2))
    assert abs(m.agc[0]) < 0.01, m.agc[0]


def test_mute_solo_tx():
    s = flat_state()
    m = Mixer(s)
    assert m.audible(s) == [True] * 4
    s["ch"][1]["mute"] = True
    assert m.audible(s) == [True, False, True, True]
    s["ch"][2]["solo"] = True
    assert m.audible(s) == [False, False, True, False]
    s["ch"][2]["solo"] = False
    s["ch"][1]["mute"] = False
    # Voreinstellung "any": sendet irgendein Funkgerät, sind alle stumm
    m.set_tx(0, True)
    assert m.audible(s) == [False] * 4
    for c in s["ch"]:
        c["txmute"] = "own"
    assert m.audible(s) == [False, True, True, True]
    s["ch"][0]["txmute"] = "off"
    s["ch"][2]["txmute"] = "any"
    assert m.audible(s) == [True, True, False, True]
    # TX-Stummschaltung wirkt im Signal
    s = flat_state()
    m = Mixer(s)
    m.set_tx(3, True)
    y = run(m, tone(1000, 0.1))
    assert out_level(y) < -100


def test_tx_timeout_and_legacy():
    m = Mixer(flat_state())
    m.set_tx(1, True, now=100.0)
    assert not m.expire_tx(now=109.0) and m.tx[1]
    m.set_tx(1, True, now=109.0)                 # Herzschlag
    assert not m.expire_tx(now=118.0) and m.tx[1]
    assert m.expire_tx(now=119.5) and not m.tx[1]
    s = sanitize_state({"ch": [{"txmute": True}, {"txmute": False}, {"txmute": "own"}, {"txmute": "x"}]})
    assert [c["txmute"] for c in s["ch"]] == ["own", "off", "own", "any"]
    assert apply_set(s, "ch.0.txmute", "any") == "any"
    try:
        apply_set(s, "ch.0.txmute", "immer")
        raise AssertionError("ungültiger Wert angenommen")
    except ValueError:
        pass


def test_api_tx():
    """HTTP-Schnittstelle für den Shack-Server, über einen echten Socket."""
    import asyncio
    import json
    import os
    import tempfile
    from audiomix.server import App, Store

    async def get(port, path):
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        await w.drain()
        data = await r.read()
        w.close()
        head, _, body = data.partition(b"\r\n\r\n")
        return int(head.split()[1]), json.loads(body)

    async def main():
        tmp = tempfile.mkdtemp()
        m = Mixer(flat_state())
        app = App(m, Store(os.path.join(tmp, "s.json")), tmp, {"mode": "sim"})
        srv = asyncio.create_task(app.serve("127.0.0.1", 18765))
        await asyncio.sleep(0.3)
        code, b = await get(18765, "/api/tx?all=0,1,0,0")
        assert code == 200 and b["tx"] == [False, True, False, False] and b["timeout"] == 10.0
        code, b = await get(18765, "/api/tx?ch=1&on=1")
        assert b["tx"] == [True, True, False, False]
        code, b = await get(18765, "/api/tx?all=1,0")
        assert code == 400
        code, b = await get(18765, "/api/tx?ch=7&on=1")
        assert code == 400
        code, b = await get(18765, "/api/state")
        assert b["tx"] == [True, True, False, False] and b["state"]["ch"][0]["txmute"] == "any"
        srv.cancel()
    asyncio.run(main())


def test_lite_client():
    """Schlanker Client (Remote-Pult): Zustand und Änderungen ja, Pegel/Spektren/Systemwerte nein."""
    import asyncio
    import base64
    import json
    import os
    import struct
    import tempfile
    from audiomix.server import App, Store

    async def connect(port):
        r, w = await asyncio.open_connection("127.0.0.1", port)
        key = base64.b64encode(os.urandom(16)).decode()
        w.write(("GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        await w.drain()
        await r.readuntil(b"\r\n\r\n")
        return r, w

    async def send(w, obj):
        d = json.dumps(obj).encode()
        mask = os.urandom(4)
        hdr = bytes([0x81, 0x80 | len(d)]) if len(d) < 126 else bytes([0x81, 0x80 | 126]) + struct.pack("!H", len(d))
        w.write(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(d)))
        await w.drain()

    async def recv_all(r, secs):
        out = []
        end = asyncio.get_running_loop().time() + secs
        while True:
            left = end - asyncio.get_running_loop().time()
            if left <= 0:
                return out
            try:
                h = await asyncio.wait_for(r.readexactly(2), left)
            except asyncio.TimeoutError:
                return out
            n = h[1] & 127
            if n == 126:
                n = struct.unpack("!H", await r.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", await r.readexactly(8))[0]
            out.append(json.loads(await r.readexactly(n)))

    async def main():
        tmp = tempfile.mkdtemp()
        m = Mixer(flat_state())
        app = App(m, Store(os.path.join(tmp, "s.json")), tmp, {"mode": "sim"})
        srv = asyncio.create_task(app.serve("127.0.0.1", 18766))
        await asyncio.sleep(0.3)
        lr, lw = await connect(18766)
        fr, fw = await connect(18766)
        await send(lw, {"type": "hello", "lite": True})
        await send(fw, {"type": "hello"})
        await asyncio.sleep(0.2)
        await send(fw, {"type": "set", "path": "ch.2.mute", "value": True})
        lite = await recv_all(lr, 1.0)
        full = await recv_all(fr, 0.3)
        types = [x["type"] for x in lite]
        assert types and types[0] == "state", types
        assert {"type": "set", "path": "ch.2.mute", "value": True} in lite
        assert not {"meters", "spectrum", "sys", "update"} & set(types), types
        assert {"meters", "spectrum", "sys"} <= {x["type"] for x in full}
        # Änderung vom Pult geht an die Weboberfläche
        await send(lw, {"type": "set", "path": "ch.0.vol", "value": -12.5})
        full = await recv_all(fr, 0.5)
        assert {"type": "set", "path": "ch.0.vol", "value": -12.5} in full
        assert app.store.current["ch"][0]["vol"] == -12.5
        for w in (lw, fw):
            w.close()
        srv.cancel()
    asyncio.run(main())


def test_usb_remote():
    """Remote-Pult über USB (serielle Zeilen, hier über ein pty)."""
    import asyncio
    import json
    import os
    import pty
    import tempfile
    from audiomix import remote
    from audiomix.server import App, Store

    remote.HELLO_WAIT = 1.0
    remote.RX_TIMEOUT = 1.5
    remote.SCAN_EVERY = 0.2
    remote.RETRY_AFTER = 0.5

    async def lines(fd, secs):
        out, buf = [], b""
        loop = asyncio.get_running_loop()
        end = loop.time() + secs
        while loop.time() < end:
            try:
                buf += os.read(fd, 65536)
            except BlockingIOError:
                await asyncio.sleep(0.02)
                continue
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                out.append(json.loads(ln))
        return out

    async def main():
        tmp = tempfile.mkdtemp()
        m = Mixer(flat_state())
        app = App(m, Store(os.path.join(tmp, "s.json")), tmp, {"mode": "sim"})
        master, slave = pty.openpty()
        os.set_blocking(master, False)
        path = os.ttyname(slave)
        task = asyncio.create_task(remote.RemoteLink(app, path).run())
        await asyncio.sleep(0.5)
        # Vor dem hello schreibt der Mixer nichts, Log-Zeilen werden ignoriert
        os.write(master, b"AUDIOMIX Remote Console v0.2.0\n[link] boot\n")
        assert await lines(master, 0.5) == []
        assert not app.clients
        os.write(master, b'{"type":"hello","lite":true,"fw":"0.2.0"}\n')
        got = await lines(master, 0.8)
        assert got and got[0]["type"] == "state", got
        assert len(app.clients) == 1
        # Pult -> Mixer
        os.write(master, b'{"type":"set","path":"ch.1.vol","value":-7.5}\n{"type":"set","path":"ch.3.mute","value":true}\n')
        await asyncio.sleep(0.3)
        assert app.store.current["ch"][1]["vol"] == -7.5
        assert app.store.current["ch"][3]["mute"] is True
        # Weboberfläche -> Pult (nur set, keine Pegel/Spektren)
        class Fake:
            alive, hello, lite = True, True, False
            async def send(self, obj):
                pass
        await app.on_message(Fake(), {"type": "set", "path": "ch.0.mute", "value": True})
        os.write(master, b'{"type":"ping"}\n')
        got = await lines(master, 0.5)
        assert {"type": "set", "path": "ch.0.mute", "value": True} in got, got
        assert {"type": "pong"} in got
        assert not {"meters", "spectrum", "sys"} & {x["type"] for x in got}
        # Pult stumm: nach RX_TIMEOUT wieder abgemeldet
        await asyncio.sleep(2.0)
        assert not app.clients
        task.cancel()
        os.close(master)
        os.close(slave)
    asyncio.run(main())


def test_usb_remote_candidates():
    from audiomix import remote
    assert remote.candidates("off") == []
    assert remote.candidates("/dev/ttyXYZ") == ["/dev/ttyXYZ"]
    assert isinstance(remote.candidates("auto"), list)   # ohne Pult am Rechner: leer


def test_ssh_access():
    """SSH-Zugang aus der Weboberfläche (mit nachgebautem Hilfsprogramm)."""
    import asyncio
    import os
    import tempfile
    from audiomix import system
    from audiomix.server import App, Store

    tmp = tempfile.mkdtemp()
    helper = os.path.join(tmp, "audiomix-ssh")
    flag = os.path.join(tmp, "configured")
    pwfile = os.path.join(tmp, "pw")
    with open(helper, "w") as f:
        f.write(f"""#!/bin/bash
case "$1" in
  status) if [ -f {flag} ]; then echo '{{"configured":true,"user":"'$(cat {flag})'","active":true}}';
          else echo '{{"configured":false,"user":"","active":false}}'; fi ;;
  setup) [ -f {flag} ] && {{ echo "access already set up" >&2; exit 3; }}
         IFS= read -r pw; printf %s "$pw" > {pwfile}; echo "$2" > {flag}; echo ok ;;
  enable) [ -f {flag} ] || exit 3; echo ok ;;
esac
""")
    os.chmod(helper, 0o755)
    old = system.SSH_HELPER
    system.SSH_HELPER = helper
    os.environ["AUDIOMIX_SSH_NOSUDO"] = "1"
    try:
        ssh = system.SshAccess()
        st = ssh.status()
        assert st["available"] and not st["configured"] and not st["active"]
        assert ssh.setup("Admin", "longenough")[0] is False         # Grossbuchstaben
        assert ssh.setup("root", "longenough")[0] is False
        assert ssh.setup("audiomix", "longenough")[0] is False
        assert ssh.setup("admin", "short")[0] is False
        assert ssh.setup("admin", "two\nlines!")[0] is False
        assert ssh.enable()[0] is False                             # noch kein Benutzer
        ok, msg = ssh.setup("admin", "geheim: 123 äö")
        assert ok, msg
        assert open(pwfile).read() == "geheim: 123 äö"             # Passwort über stdin, nicht als Argument
        st = ssh.status()
        assert st["configured"] and st["user"] == "admin" and st["active"]
        ok, msg = ssh.setup("hacker", "anotherpass")                # nur einmal
        assert not ok and "already" in msg

        # über die Server-Nachrichten
        m = Mixer(flat_state())
        app = App(m, Store(os.path.join(tmp, "s.json")), tmp, {"mode": "sim"})
        sent = []

        class C:
            alive, hello, lite = True, True, False
            async def send(self, obj):
                sent.append(obj)
        asyncio.run(app.on_message(C(), {"type": "ssh_status"}))
        assert sent[-1]["type"] == "ssh" and sent[-1]["configured"]
        sent.clear()
        asyncio.run(app.on_message(C(), {"type": "ssh_setup", "user": "x", "password": "12345678"}))
        notice = [x for x in sent if x["type"] == "notice"][0]
        assert notice["ok"] is False
        assert "12345678" not in str(sent)                          # Passwort geht nie zurück
    finally:
        system.SSH_HELPER = old
        os.environ.pop("AUDIOMIX_SSH_NOSUDO", None)

    # ohne Hilfsprogramm (Entwicklungsrechner): sauber "nicht verfügbar"
    system.SSH_HELPER = os.path.join(tmp, "fehlt")
    try:
        st = system.SshAccess().status()
        assert st["available"] is False and st["reason"]
    finally:
        system.SSH_HELPER = old


def test_knob_view():
    """Knob: kompaktes Spektrum eines Kanals und Pegel mit 10 Hz, über USB (pty)."""
    import asyncio
    import json
    import os
    import pty
    import tempfile
    from audiomix import remote
    from audiomix.server import App, Store, downsample, parse_view

    assert parse_view({"ch": 2, "bins": 40}) == {"ch": 2, "bins": 40}
    assert parse_view({"ch": 4}) == {"ch": 4, "bins": 40}
    assert parse_view({"ch": 5}) is None and parse_view("x") is None
    assert parse_view({"ch": 0, "bins": 1000})["bins"] == 80
    row = list(range(256))
    d = downsample(row, 40)
    assert len(d) == 40 and d[0] == 5 and d[-1] == 255      # Maximum je Gruppe

    remote.SCAN_EVERY = 0.2

    async def lines(fd, secs):
        out, buf = [], b""
        loop = asyncio.get_running_loop()
        end = loop.time() + secs
        while loop.time() < end:
            try:
                buf += os.read(fd, 65536)
            except BlockingIOError:
                await asyncio.sleep(0.02)
                continue
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                out.append(json.loads(ln))
        return out

    async def main():
        tmp = tempfile.mkdtemp()
        m = Mixer(flat_state())
        app = App(m, Store(os.path.join(tmp, "s.json")), tmp, {"mode": "sim"})
        master, slave = pty.openpty()
        os.set_blocking(master, False)
        tick = asyncio.create_task(app.ticker())
        link = asyncio.create_task(remote.RemoteLink(app, os.ttyname(slave)).run())
        await asyncio.sleep(0.4)
        os.write(master, b'{"type":"hello","lite":true,"fw":"knob","view":{"ch":1,"bins":40}}\n')
        got = await lines(master, 1.0)
        types = [x["type"] for x in got]
        assert types[0] == "state", types
        views = [x for x in got if x["type"] == "view"]
        assert 6 <= len(views) <= 12, len(views)                 # etwa 10 pro Sekunde
        v = views[-1]
        assert v["ch"] == 1 and len(v["spec"]) == 40 and len(v["lvl"]) == 4
        assert not {"meters", "spectrum", "sys"} & set(types)
        # Master gewählt: nur Pegel
        os.write(master, b'{"type":"view","ch":4}\n')
        got = await lines(master, 0.5)
        v = [x for x in got if x["type"] == "view"][-1]
        assert v["ch"] == 4 and "spec" not in v and len(v["lvl"]) == 4
        assert len(json.dumps(v)) < 200
        link.cancel()
        tick.cancel()
        os.close(master)
        os.close(slave)
    asyncio.run(main())


def test_master_outputs():
    s = flat_state()
    s["master"].update(spk_on=False, phones=-6.0)
    m = Mixer(s)
    y = run(m, tone(1000, 0.1))
    assert out_level(y, 0) < -100
    assert abs(out_level(y, 2) - (db(0.1) - 3 - 6)) < 0.2
    s["master"]["mute"] = True
    m.set_state(s)
    y = run(m, tone(1000, 0.1))
    assert np.max(np.abs(y[len(y) // 2:])) < 1e-9
    s = flat_state()
    s["ch"][0]["vol"] = VOL_OFF
    m = Mixer(s)
    assert np.max(np.abs(run(m, tone(1000, 0.1)))) == 0


def test_apply_set_and_sanitize():
    s = sanitize_state({"master": {"spk": 99}, "ch": [{"vol": -999, "name": "X" * 40, "bp": {"lo": 2000, "hi": 2010}}]})
    assert s["master"]["spk"] == 0 and s["ch"][0]["vol"] == VOL_OFF and len(s["ch"][0]["name"]) == 12
    assert s["ch"][0]["bp"]["hi"] - s["ch"][0]["bp"]["lo"] >= 100
    assert apply_set(s, "ch.3.notch.q", 999) == 40
    assert apply_set(s, "ch.1.mode", "cw") == "cw" and s["ch"][1]["bp"]["hi"] == 950
    assert apply_set(s, "ch.1.bp.lo", 940) == 850       # bleibt 100 Hz unter hi
    assert apply_set(s, "master.mono", 1) is True
    assert apply_set(s, "ch.0.color", "pink") == "pink" and apply_set(s, "ch.0.src.in", 99) == 32
    assert apply_set(s, "ch.0.src.dev", "  FTDX-10 USB  ") == "FTDX-10 USB"
    assert sanitize_state({"ch": [{"color": "rot", "src": {"dev": 5, "in": "x"}}]})["ch"][0]["color"] == "lime"
    for bad in ("__class__", "ch.4.vol", "ch.0.agc.speed", "ch.-1.vol", "master.x", "ch.0.mode", "ch.0.color",
                "ch.0.src.x"):
        try:
            apply_set(s, bad, "nan" if bad != "ch.0.mode" else "fm")
            raise AssertionError(f"hätte abgelehnt werden müssen: {bad}")
        except ValueError:
            pass
    try:
        apply_set(s, "ch.0.vol", float("nan"))
        raise AssertionError("NaN angenommen")
    except ValueError:
        pass


def _ring_run(ppm, wblock=480, rblock=256, secs=60):
    """Funkgerät mit eigenem Takt (ppm) schreibt 440 Hz in Blöcken, das Interface liest im eigenen Takt."""
    fs_w = FS * (1 + ppm * 1e-6)
    ring = SourceRing(2, rblock)
    tw = tr = 0.0
    nw = 0
    outs = []
    while tr < secs:
        if tw <= tr:
            t = (nw + np.arange(wblock)) / fs_w
            ring.write(np.stack([np.sin(2 * math.pi * 440 * t), np.zeros(wblock)], axis=1))
            nw += wblock
            tw += wblock / fs_w
        else:
            outs.append(ring.read(rblock)[:, 0])
            tr += rblock / FS
    return ring, np.concatenate(outs)


def test_usb_ring_drift():
    for ppm in (150, -150, 0):
        ring, y = _ring_run(ppm)
        assert ring.underruns == 0 and ring.overruns == 0, (ppm, ring.underruns, ring.overruns)
        assert abs((ring.ratio - 1) * 1e6 - ppm) < 30, (ppm, ring.ratio)
        z = y[FS * 20:]                       # nach dem Einschwingen
        # Sinus ohne Sprünge: zweite Ableitung bleibt klein (Knacken wäre ein Ausreisser)
        d2 = np.abs(np.diff(z, 2))
        assert d2.max() < 2.5 * (2 * math.pi * 440 / FS) ** 2 + 2e-4, (ppm, d2.max())
        assert abs(np.max(np.abs(z)) - 1) < 0.01


def test_audio_manager_sources():
    """Haupt-Interface plus USB-Funkgerät mit nachgebautem sounddevice."""
    import argparse
    import types
    from audiomix.__main__ import AudioManager
    from audiomix.dsp import src_signature
    made = []

    class Stream:
        def __init__(self, **kw):
            self.kw, self.active, self.latency = kw, True, (0.005, 0.005)
            made.append(self)

        def start(self):
            pass

        def abort(self):
            self.active = False

        def close(self):
            pass
    devs = [{"name": "bcm2835 Headphones", "max_input_channels": 0, "max_output_channels": 2},
            {"name": "UMC404HD 192k: USB Audio (hw:2,0)", "max_input_channels": 4, "max_output_channels": 4},
            {"name": "USB Audio CODEC: Audio (hw:3,0)", "max_input_channels": 2, "max_output_channels": 2}]
    sd = types.SimpleNamespace(_terminate=lambda: None, _initialize=lambda: None, Stream=Stream, InputStream=Stream,
                               default=types.SimpleNamespace(device=(0, 0)),
                               query_devices=lambda i=None: devs if i is None else devs[i])
    s = flat_state()
    for c in s["ch"]:
        c["pan"] = -1.0
    apply_set(s, "ch.2.src.dev", "USB Audio CODEC: Audio")
    apply_set(s, "ch.2.src.in", 2)
    apply_set(s, "ch.3.src.dev", "Xiegu fehlt")
    m, info = Mixer(s), {}
    am = AudioManager(m, argparse.Namespace(device="UMC404", speaker=[1, 2], phones=[3, 4], block=N), info)
    assert am._open(sd)
    usb, main = made
    assert usb.kw["device"] == 2 and usb.kw["channels"] == 2 and main.kw["device"] == (1, 1)
    assert info["src_status"] == ["ok", "ok", "ok", "device missing"], info["src_status"]
    assert [d["name"] for d in info["devices"]] == ["USB Audio CODEC: Audio"]
    t = np.arange(N * 40) / FS
    uin = np.zeros((len(t), 2), np.float32)
    uin[:, 1] = 0.1 * np.sin(2 * math.pi * 1000 * t)
    outs = []
    for k in range(40):
        usb.kw["callback"](uin[k * N:(k + 1) * N], N, None, None)
        o = np.zeros((N, 4), np.float32)
        main.kw["callback"](np.zeros((N, 4), np.float32), o, N, None, None)
        outs.append(o)
    o = np.concatenate(outs)[N * 20:]
    assert abs(np.abs(o[:, 0]).max() - 0.1) < 0.002 and np.abs(o[:, 1]).max() < 1e-6
    apply_set(s, "ch.2.src.in", 1)
    m.set_state(s)
    assert src_signature(m.state) != am.sig
    am._close()
    assert not usb.active and not main.active


def test_system_info_and_update_check():
    """Systemwerte aus /proc und Update-Prüfung gegen ein lokales 'GitHub'."""
    import os
    import subprocess
    import tempfile
    from audiomix import system

    si = system.SysInfo()
    si.read()
    r = si.read()
    assert r["type"] == "sys" and r["mem_total"] and 0 < r["mem_used"] <= r["mem_total"] and r["uptime"] > 0
    assert r["cpu"] is None or 0 <= r["cpu"] <= 100

    tmp = tempfile.mkdtemp()
    origin, clone, helper = os.path.join(tmp, "origin"), os.path.join(tmp, "app"), os.path.join(tmp, "helper")

    def git(*a, cwd=None):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True,
                       capture_output=True)
    git("init", "-q", "-b", "main", origin)
    for i in range(1, 4):
        with open(os.path.join(origin, "f.txt"), "w") as f:
            f.write(str(i))
        git("add", ".", cwd=origin)
        git("commit", "-q", "-m", f"Änderung {i}", cwd=origin)
        if i == 1:
            git("clone", "-q", origin, clone)
    old = (system.ROOT, system.UPDATE_HELPER, system.UPDATE_STATE)
    system.ROOT, system.UPDATE_HELPER, system.UPDATE_STATE = clone, helper, os.path.join(tmp, "st.json")
    try:
        u = system.Updater()
        assert u.available() == (False, "update helper missing (install with deploy/install.sh)")
        open(helper, "w").close()
        assert u.available()[0]
        u.check()
        st = u.status()
        assert st["behind"] == 2 and [c["subject"] for c in st["commits"]] == ["Änderung 3", "Änderung 2"], st
        assert st["version"]["commit"]["subject"] == "Änderung 1" and not st["running"]
        system.ROOT = tmp                                  # keine Git-Kopie
        assert not system.Updater().available()[0]
    finally:
        system.ROOT, system.UPDATE_HELPER, system.UPDATE_STATE = old
    assert system.power("reboot!") == (False, "unknown action")


def test_sim_and_speed():
    m, sim = Mixer(), ShackSim()
    blocks = int(10 * FS / N)
    t0 = time.perf_counter()
    for _ in range(blocks):
        y = m.process(sim.block(N))
    dt = time.perf_counter() - t0
    met = m.read_meters()
    spec = m.spectrum()
    assert len(spec["pre"]) == NCH and len(spec["post"][0]) == 256
    assert all(v > -60 for v in met["in"]), met
    assert np.isfinite(y).all()
    t1 = time.perf_counter()
    for _ in range(100):
        m.spectrum()
    st = (time.perf_counter() - t1) / 100
    print(f"  Rechenzeit {dt / 10 * 100:.2f} % Echtzeit ({dt / blocks * 1e6:.0f} µs pro Block à {N}), "
          f"Spektren {st * 1e3:.1f} ms")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK ", name)
