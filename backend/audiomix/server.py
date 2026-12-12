"""HTTP + WebSocket-Server (nur Standardbibliothek).

GET /                 -> web/index.html
GET /ws               -> WebSocket mit dem im README beschriebenen JSON-Protokoll
GET /api/state        -> aktueller Zustand als JSON
GET /api/tx?ch=1&on=1 -> Sendezustand eines Funkgeräts (ch = 1..4)
GET /api/tx?all=1,0,0,0 -> Sendezustand aller vier Funkgeräte auf einmal
                         Beides kommt vom Shack-Server (CAT). Ein gemeldetes
                         Senden verfällt nach 10 s ohne erneute Meldung.
"""
import asyncio
import base64
import copy
import hashlib
import json
import logging
import mimetypes
import os
import struct
import urllib.parse

from .dsp import MODES, NCH, apply_set, sanitize_state
from .system import SshAccess, SysInfo, Updater, power, version_info

log = logging.getLogger("audiomix.server")
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MSG = 1 << 20


class Store:
    """Aktueller Zustand, gespeichert als JSON."""

    def __init__(self, path):
        self.path = path
        self.current = sanitize_state(None)
        try:
            with open(path) as f:
                d = json.load(f)
            self.current = sanitize_state(d.get("state"))
        except FileNotFoundError:
            pass
        except Exception as e:  # beschädigte Datei: mit Defaults weiter
            log.warning("Zustand nicht lesbar (%s), nehme Defaults", e)

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"state": self.current}, f, indent=1)
            os.replace(tmp, self.path)
        except OSError as e:  # z. B. schreibgeschütztes Dateisystem
            log.warning("Speichern fehlgeschlagen: %s", e)


VIEW_BINS = (8, 80)       # erlaubte Anzahl Spektrum-Balken für Steuergeräte


def parse_view(v):
    """Ansicht eines Steuergeräts: Kanal 0..3 (Spektrum + Pegel) oder 4 (Master, nur Pegel)."""
    if not isinstance(v, dict):
        return None
    try:
        ch = int(v.get("ch", 0))
        bins = int(v.get("bins", 40))
    except (TypeError, ValueError):
        return None
    if not 0 <= ch <= 4:
        return None
    return {"ch": ch, "bins": max(VIEW_BINS[0], min(VIEW_BINS[1], bins))}


def downsample(row, n):
    """256 Spektrum-Werte (dB) auf n Balken: Maximum je Gruppe, damit Spitzen sichtbar bleiben."""
    out = []
    for i in range(n):
        a = i * len(row) // n
        b = max(a + 1, (i + 1) * len(row) // n)
        out.append(max(row[a:b]))
    return out


def view_msg(view, spec, meters):
    """Kompakte Anzeige für den Knob: Spektrum nach dem Filter und Ausgangspegel."""
    m = {"type": "view", "ch": view["ch"], "lvl": meters["out"], "L": meters["L"], "R": meters["R"]}
    if view["ch"] < 4:
        m["spec"] = downsample(spec["post"][view["ch"]], view["bins"])
    return m


class Client:
    def __init__(self, writer):
        self.writer = writer
        self.lock = asyncio.Lock()
        self.alive = True
        self.hello = False  # erst nach "hello" laufende Pegel usw.
        self.lite = False   # Steuergerät (z. B. Remote-Pult): keine Pegel, Spektren, Systemwerte
        self.view = None    # Knob-Anzeige: {"ch": 0..4, "bins": n} -> kompakte "view"-Nachrichten

    async def send(self, obj):
        if not self.alive:
            return
        data = json.dumps(obj, separators=(",", ":")).encode()
        n = len(data)
        if n < 126:
            hdr = struct.pack("!BB", 0x81, n)
        elif n < 65536:
            hdr = struct.pack("!BBH", 0x81, 126, n)
        else:
            hdr = struct.pack("!BBQ", 0x81, 127, n)
        try:
            async with self.lock:
                self.writer.write(hdr + data)
                await asyncio.wait_for(self.writer.drain(), 2.0)
        except Exception:
            self.alive = False

    async def send_raw(self, op, payload=b""):
        try:
            async with self.lock:
                self.writer.write(struct.pack("!BB", 0x80 | op, len(payload)) + payload)
                await self.writer.drain()
        except Exception:
            self.alive = False


async def ws_read(reader):
    """Liest eine vollständige Nachricht. Gibt (opcode, bytes) zurück."""
    buf, first_op = b"", None
    while True:
        b1, b2 = await reader.readexactly(2)
        op, fin, ln = b1 & 0x0F, b1 & 0x80, b2 & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", await reader.readexactly(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", await reader.readexactly(8))[0]
        if ln + len(buf) > MAX_MSG:
            raise ValueError("Nachricht zu gross")
        mask = await reader.readexactly(4) if b2 & 0x80 else None
        data = await reader.readexactly(ln)
        if mask and ln:
            m = (mask * (ln // 4 + 1))[:ln]
            data = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(ln, "big")
        if op >= 0x8:  # Steuerframes stehen für sich
            return op, data
        if first_op is None:
            first_op = op
        buf += data
        if fin:
            return first_op, buf


class App:
    def __init__(self, mixer, store, webroot, info, rescan=None, remote="off"):
        self.mixer = mixer
        self.rescan = rescan
        self.store = store
        self.webroot = os.path.abspath(webroot)
        self.info = info
        self.clients = set()
        self.remote = remote   # Remote-Pult über USB: "auto", "off" oder Gerätepfad
        self._save_task = None
        self.sysinfo = SysInfo()
        self.updater = Updater()
        self.ssh = SshAccess()
        self.info["version"] = version_info()
        mixer.set_state(store.current)

    # -- Zustand -----------------------------------------------------------
    def state_msg(self):
        return {"type": "state", "state": self.store.current, "info": self.info, "tx": list(self.mixer.tx),
                "modes": {k: v["label"] for k, v in MODES.items()}}

    def _schedule_save(self):
        if self._save_task:
            self._save_task.cancel()

        async def later():
            await asyncio.sleep(3)
            self.store.save()
        self._save_task = asyncio.create_task(later())

    async def broadcast(self, obj, skip=None, heavy=False):
        """An alle Clients; heavy=True (Pegel, Spektren, Systemwerte) nicht an schlanke Clients."""
        for c in list(self.clients):
            if c is not skip and not (heavy and (c.lite or not c.hello)):
                await c.send(obj)

    async def set_tx(self, ch, on):
        """Sendezustand eines Funkgeräts (0..3), vom Shack-Server (CAT) oder zum Testen aus der Oberfläche."""
        if not 0 <= ch < NCH:
            raise ValueError("Kanal")
        before = list(self.mixer.tx)
        self.mixer.set_tx(ch, on)
        if self.mixer.tx != before:
            log.info("TX %s: %s", ch + 1, "an" if on else "aus")
            await self.broadcast({"type": "tx", "tx": list(self.mixer.tx)})

    async def on_message(self, client, msg):
        t = msg.get("type")
        st = self.store
        if t == "hello":
            client.lite = msg.get("lite") is True
            client.hello = True
            client.view = parse_view(msg.get("view"))
            await client.send(self.state_msg())
            if not client.lite:
                await client.send(self.sysinfo.read())
                await client.send(self.updater.status())
                await client.send(await asyncio.to_thread(self.ssh.status))
        elif t == "ssh_status":
            await client.send(await asyncio.to_thread(self.ssh.status))
        elif t == "ssh_setup":
            ok, message = await asyncio.to_thread(self.ssh.setup, msg.get("user"), msg.get("password"))
            log.info("SSH-Zugang einrichten (%s): %s", msg.get("user"), "ok" if ok else message)
            await client.send({"type": "notice", "ok": ok, "message": message})
            await self.broadcast(await asyncio.to_thread(self.ssh.status), heavy=True)
        elif t == "ssh_enable":
            ok, message = await asyncio.to_thread(self.ssh.enable)
            await client.send({"type": "notice", "ok": ok, "message": message})
            await self.broadcast(await asyncio.to_thread(self.ssh.status), heavy=True)
        elif t == "view":                      # Knob wählt einen anderen Kanal
            client.view = parse_view(msg)
        elif t == "ping":                      # Lebenszeichen des USB-Pults
            await client.send({"type": "pong"})
        elif t == "update_status":
            await client.send(self.updater.status())
        elif t == "update_check":
            await asyncio.to_thread(self.updater.check)
            await self.broadcast(self.updater.status())
        elif t == "update_run":
            ok, message = await asyncio.to_thread(self.updater.run)
            await self.broadcast({"type": "notice", "ok": ok, "message": message})
            await self.broadcast(self.updater.status())
        elif t == "power":
            action = msg.get("action")
            if action in ("reboot", "poweroff"):
                await self.broadcast({"type": "notice", "ok": True,
                                      "message": "Rebooting ..." if action == "reboot" else "Shutting down ..."})
                ok, message = await asyncio.to_thread(power, action)
                await self.broadcast({"type": "notice", "ok": ok, "message": message})
        elif t == "set":
            path = str(msg.get("path"))
            try:
                v = apply_set(st.current, path, msg.get("value"))
            except (ValueError, TypeError, KeyError) as e:
                log.info("set abgelehnt: %s", e)
                return
            self.mixer.set_state(st.current)
            self._schedule_save()
            if path.endswith(".mode"):
                # Betriebsart ändert mehrere Werte
                await self.broadcast(self.state_msg())
            elif ".bp." in path:
                # Die Grenzen schieben sich gegenseitig: beide an die anderen Clients,
                # dem Absender nur, wenn sein Wert begrenzt wurde (sonst ruckelt das Ziehen)
                pre = path.rsplit(".", 1)[0]
                bp = st.current["ch"][int(path.split(".")[1])]["bp"]
                for k in ("lo", "hi"):
                    await self.broadcast({"type": "set", "path": f"{pre}.{k}", "value": bp[k]}, skip=client)
                try:
                    clamped = float(msg.get("value")) != v
                except (TypeError, ValueError):
                    clamped = True
                if clamped:
                    await client.send({"type": "set", "path": path, "value": v})
            else:
                await self.broadcast({"type": "set", "path": path, "value": v}, skip=client)
        elif t == "rescan":
            # Geräte neu suchen (z. B. USB-Funkgerät eingesteckt); die neue Liste kommt mit dem nächsten state
            if self.rescan:
                self.rescan()
        elif t == "tx":
            try:
                await self.set_tx(int(msg.get("ch", -1)), bool(msg.get("on")))
            except (ValueError, TypeError):
                pass

    # -- Verbindungen ------------------------------------------------------
    async def handle(self, reader, writer):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        except Exception:
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, _ = lines[0].split(" ", 2)
        except ValueError:
            writer.close()
            return
        hdr = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                hdr[k.strip().lower()] = v.strip()
        path, _, query = target.partition("?")
        if path == "/ws" and "websocket" in hdr.get("upgrade", "").lower():
            await self._ws(reader, writer, hdr)
        elif path.startswith("/api/"):
            await self._api(writer, path, urllib.parse.parse_qs(query))
        else:
            await self._http(writer, method, path)

    async def _api(self, writer, path, q):
        code, body = 200, None
        try:
            if path == "/api/state":
                body = self.state_msg()
            elif path == "/api/tx":
                truthy = ("1", "true", "on", "tx")
                if "all" in q:
                    vals = [v.strip().lower() in truthy for v in q["all"][0].split(",")]
                    if len(vals) != NCH:
                        raise ValueError("all")
                    for ch, on in enumerate(vals):
                        await self.set_tx(ch, on)
                else:
                    ch = int(q["ch"][0]) - 1
                    await self.set_tx(ch, q.get("on", ["1"])[0].lower() in truthy)
                body = {"ok": True, "tx": list(self.mixer.tx), "timeout": self.mixer.tx_timeout}
            else:
                code, body = 404, {"error": "unknown"}
        except (KeyError, ValueError, IndexError):
            code, body = 400, {"error": "give ch=1..4 and on=0/1, or all=0,0,0,0"}
        data = json.dumps(body).encode()
        writer.write((f"HTTP/1.1 {code} {'OK' if code == 200 else 'Error'}\r\nContent-Type: application/json\r\n"
                      f"Content-Length: {len(data)}\r\nCache-Control: no-cache\r\nConnection: close\r\n\r\n").encode()
                     + data)
        try:
            await writer.drain()
        finally:
            writer.close()

    async def _http(self, writer, method, path):
        if path in ("/", ""):
            path = "/index.html"
        fp = os.path.abspath(os.path.join(self.webroot, path.lstrip("/")))
        if method not in ("GET", "HEAD") or not fp.startswith(self.webroot + os.sep) or not os.path.isfile(fp):
            body = b"not found"
            writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\nConnection: close\r\n\r\n" + body)
        else:
            with open(fp, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            writer.write((f"HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                          "Cache-Control: no-cache\r\nConnection: close\r\n\r\n").encode())
            if method == "GET":
                writer.write(body)
        try:
            await writer.drain()
        finally:
            writer.close()

    async def _ws(self, reader, writer, hdr):
        key = hdr.get("sec-websocket-key", "").encode()
        accept = base64.b64encode(hashlib.sha1(key + WS_GUID).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        await writer.drain()
        client = Client(writer)
        self.clients.add(client)
        log.info("Client verbunden (%d)", len(self.clients))
        try:
            while client.alive:
                op, data = await ws_read(reader)
                if op == 0x8:
                    await client.send_raw(0x8)
                    break
                if op == 0x9:
                    await client.send_raw(0xA, data[:125])
                    continue
                if op != 0x1:
                    continue
                try:
                    msg = json.loads(data)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    await self.on_message(client, msg)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            client.alive = False
            self.clients.discard(client)
            writer.close()
            log.info("Client getrennt (%d)", len(self.clients))

    async def ticker(self, hz=20):
        k = 0
        rev = None
        while True:
            await asyncio.sleep(1 / hz)
            if self.mixer.expire_tx():          # auch ohne Audio (Interface fehlt)
                await self.broadcast({"type": "tx", "tx": list(self.mixer.tx)})
            m = self.mixer.read_meters()
            if not self.clients:
                continue
            if k % (2 * hz) == 0:                # CPU, RAM, Temperatur alle 2 s
                await self.broadcast(self.sysinfo.read(), heavy=True)
            if k % (10 * hz) == 0 and self.updater.status()["running"]:
                await self.broadcast(self.updater.status(), heavy=True)
            if self.info.get("rev") != rev:   # Geräte geöffnet/getrennt: Liste und Status an alle
                rev = self.info.get("rev")
                await self.broadcast(self.state_msg())
            m["mode"] = self.info.get("mode")
            m["device"] = self.info.get("device")
            await self.broadcast(m, heavy=True)
            k += 1
            if k % 2 == 0:  # Spektren mit 10 Hz
                viewers = [c for c in self.clients if getattr(c, "view", None) and c.alive]
                heavy = any(c.hello and not c.lite for c in self.clients)
                if heavy or viewers:
                    spec = self.mixer.spectrum()
                    if heavy:
                        await self.broadcast(spec, heavy=True)
                    for c in viewers:
                        await c.send(view_msg(c.view, spec, m))
            for c in [c for c in self.clients if not c.alive]:
                self.clients.discard(c)

    async def serve(self, host, port):
        srv = await asyncio.start_server(self.handle, host, port)
        log.info("Web-Oberfläche: http://%s:%d/", host if host != "0.0.0.0" else "<pi-adresse>", port)
        asyncio.create_task(self.ticker())
        if self.remote not in (None, "", "off"):
            from .remote import RemoteLink
            asyncio.create_task(RemoteLink(self, self.remote).run())
        async with srv:
            await srv.serve_forever()
