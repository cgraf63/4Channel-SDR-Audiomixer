"""Remote-Pult über USB (serielle Verbindung statt WLAN).

Das ESP32-S3-Pult hängt per USB am Mixer-Pi und bekommt von dort auch den
Strom. Über die serielle Schnittstelle laufen dieselben JSON-Nachrichten wie
über den WebSocket, eine pro Zeile.

Sicherheit gegenüber anderen Geräten am Pi (z. B. CAT-Ports von Funkgeräten):
  - "auto" öffnet nur Ports mit der USB-Kennung des Seriell-Chips auf dem
    Pult-Board (WCH CH343, 1a86:55d3)
  - auf einem geöffneten Port wird erst gesendet, wenn sich das Pult mit
    {"type":"hello",...} gemeldet hat; sonst wird er nach kurzer Zeit wieder
    geschlossen
  - DTR und RTS bleiben unverändert gleich gesetzt, damit die Reset-Schaltung
    des Boards nicht auslöst
"""
import asyncio
import glob
import json
import logging
import os
import termios

log = logging.getLogger("audiomix.remote")

CONSOLE_USB_IDS = {
    ("1a86", "55d3"),   # WCH CH343 (Waveshare ESP32-S3-DEV-KIT-N8R8, Fader-Pult)
    ("303a", "1001"),   # ESP32-S3 USB Serial/JTAG (Waveshare ESP32-S3-Knob-Touch-LCD-1.8)
}
BAUD = termios.B460800
HELLO_WAIT = 8.0       # s: so lange auf das "hello" eines neuen Ports warten
RETRY_AFTER = 30.0     # s: Port ohne "hello" erst danach wieder versuchen
RX_TIMEOUT = 10.0      # s: ohne Daten vom Pult (es pingt alle 2 s) gilt es als weg
SCAN_EVERY = 3.0       # s
MAX_LINE = 65536


def usb_ids(tty):
    """(idVendor, idProduct) des USB-Geräts hinter /dev/<tty> oder None."""
    p = os.path.realpath(f"/sys/class/tty/{tty}/device")
    for _ in range(5):
        vid = os.path.join(p, "idVendor")
        if os.path.exists(vid):
            try:
                with open(vid) as f, open(os.path.join(p, "idProduct")) as g:
                    return f.read().strip().lower(), g.read().strip().lower()
            except OSError:
                return None
        p = os.path.dirname(p)
    return None


def candidates(spec):
    """Ports, auf denen ein Pult sein kann: 'auto', 'off' oder ein fester Pfad."""
    if spec in (None, "", "off"):
        return []
    if spec != "auto":
        return [spec]
    out = []
    for dev in sorted(glob.glob("/sys/class/tty/ttyACM*") + glob.glob("/sys/class/tty/ttyUSB*")):
        name = os.path.basename(dev)
        if usb_ids(name) in CONSOLE_USB_IDS:
            out.append("/dev/" + name)
    return out


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        cc = attrs[6]
        cc[termios.VMIN] = 0
        cc[termios.VTIME] = 0
        # roh, 8N1, ohne HUPCL: Schliessen lässt DTR/RTS stehen (kein Reset des Pults)
        termios.tcsetattr(fd, termios.TCSANOW,
                          [0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0, BAUD, BAUD, cc])
        termios.tcflush(fd, termios.TCIOFLUSH)
    except Exception:
        os.close(fd)
        raise
    return fd


class SerialClient:
    """Verhält sich für App wie ein WebSocket-Client."""

    def __init__(self, fd, path):
        self.fd = fd
        self.path = path
        self.alive = True
        self.hello = False
        self.lite = True
        self.view = None
        self.lock = asyncio.Lock()

    async def send(self, obj):
        if not self.alive:
            return
        data = memoryview((json.dumps(obj, separators=(",", ":")) + "\n").encode())
        loop = asyncio.get_running_loop()
        try:
            async with self.lock:
                deadline = loop.time() + 2.0
                while data:
                    try:
                        n = os.write(self.fd, data)
                        data = data[n:]
                    except BlockingIOError:
                        if loop.time() > deadline:
                            raise TimeoutError("Pult nimmt keine Daten an")
                        await asyncio.sleep(0.005)
        except Exception as e:
            log.warning("Pult %s: Senden fehlgeschlagen (%s)", self.path, e)
            self.alive = False


class RemoteLink:
    def __init__(self, app, spec="auto"):
        self.app = app
        self.spec = spec
        self.busy = set()
        self.not_before = {}   # Pfad -> Zeitpunkt für den nächsten Versuch

    async def run(self):
        if self.spec in (None, "", "off"):
            return
        log.info("Remote-Pult über USB: %s", "automatisch (CH343 1a86:55d3, ESP32-S3 303a:1001)" if self.spec == "auto" else self.spec)
        loop = asyncio.get_running_loop()
        while True:
            for path in candidates(self.spec):
                if path not in self.busy and loop.time() >= self.not_before.get(path, 0):
                    self.busy.add(path)
                    asyncio.create_task(self._port(path))
            await asyncio.sleep(SCAN_EVERY)

    async def _port(self, path):
        loop = asyncio.get_running_loop()
        try:
            fd = open_port(path)
        except OSError as e:
            log.debug("Pult %s: nicht zu öffnen (%s)", path, e)
            self.not_before[path] = loop.time() + RETRY_AFTER
            self.busy.discard(path)
            return

        q = asyncio.Queue()

        def readable():
            try:
                chunk = os.read(fd, 4096)
                q.put_nowait(chunk if chunk else None)
            except BlockingIOError:
                pass
            except OSError:
                q.put_nowait(None)   # Gerät ausgesteckt

        loop.add_reader(fd, readable)
        client = None
        buf = b""
        try:
            while True:
                timeout = RX_TIMEOUT if client else HELLO_WAIT
                try:
                    chunk = await asyncio.wait_for(q.get(), timeout)
                except asyncio.TimeoutError:
                    if client:
                        log.info("Pult %s: keine Antwort mehr", path)
                    else:
                        self.not_before[path] = loop.time() + RETRY_AFTER
                    return
                if chunk is None:
                    if client:
                        log.info("Pult %s: getrennt", path)
                    return
                buf += chunk
                if len(buf) > MAX_LINE:
                    buf = b""
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line.startswith(b"{"):
                        continue          # Log-Ausgaben der Firmware
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if client is None:
                        if msg.get("type") != "hello":
                            continue
                        client = SerialClient(fd, path)
                        self.app.clients.add(client)
                        log.info("Pult verbunden über USB: %s (Firmware %s)", path, msg.get("fw", "?"))
                    try:
                        await self.app.on_message(client, msg)
                    except Exception:
                        log.exception("Pult %s: Nachricht nicht verarbeitet", path)
                    if not client.alive:
                        return
        finally:
            loop.remove_reader(fd)
            if client:
                client.alive = False
                self.app.clients.discard(client)
            os.close(fd)
            self.busy.discard(path)
