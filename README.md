# SHACK AUDIO MIXER (4 Kanäle, Empfang)

Mischt das Empfangs-Audio von vier Funkgeräten auf Lautsprecher und Kopfhörer. Teil der SHACK-SERVER-Familie. Ein Raspberry Pi 4 rechnet pro Kanal Bandpass, Notch und AGC. Bedient wird der Mixer über eine Weboberfläche im Stil des Shack-Servers.

![Weboberfläche](docs/oberflaeche.png)

## Signalweg

```
FTDX10  DATA OUT (RTTY/DATA, Pin 5) ──Trenntrafo──> UMC404HD IN 1 ─┐
RGO One ACC1 / Lautsprecher-Ausgang ──Trenntrafo──> UMC404HD IN 2 ─┤
FTX-1   fester Pegel / Kopfhörer    ──Trenntrafo──> UMC404HD IN 3 ─┼─USB─> Raspberry Pi 4 ─USB─> UMC404HD
QMX+    Kopfhörer                   ──Trenntrafo──> UMC404HD IN 4 ─┘                         ├─ OUT 1/2: Lautsprecher
                                                                                             └─ OUT 3/4: Kopfhörer
```

- Der Mixer hört nur zu. Er hat keine Verbindung zu PTT oder CAT der Funkgeräte.
- Das Mikrofon bleibt bewusst getrennt: Der MIC-VOICE-PROCESSOR läuft auf einem eigenen Pi und speist nur den Haupttransceiver. Die anderen Funkgeräte haben eigene Mikrofone. Empfang und Senden beeinflussen sich so nicht, auch nicht durch HF-Einstreuung oder Masseschleifen.
- Die USB-Anschlüsse von FTDX10 und QMX+ bleiben frei für den PC (WSJT-X).
- Pro Eingang ein 1:1-Trenntrafo (NF-Übertrager 600 Ω : 600 Ω) gegen Brummschleifen. Sekundärseite symmetrisch auf Spitze/Ring der 6,3-mm-Klinke.

### Audio-Abgriff pro Funkgerät

| Kanal | Gerät | Abgriff | Pegel | Voreinstellung |
|---|---|---|---|---|
| 1 | FTDX10 | DATA OUT, Pin 5 am RTTY/DATA-Anschluss | fest | SSB |
| 2 | RGO One | ACC1 oder externer Lautsprecher-Ausgang | **offen**: liefert ACC1 einen festen Pegel? | CW |
| 3 | FTX-1 | Buchse mit festem Pegel, sonst Kopfhörer | **offen**: welche Buchse? | DIGI |
| 4 | QMX+ | Kopfhörer (USB gehört WSJT-X) | hängt vom Lautstärkeregler ab | SSB |

Statt über einen analogen Eingang kann jeder Kanal auch direkt von einem **USB-Funkgerät** am Pi kommen (siehe Setup). Ein USB-Audiogerät kann aber nur ein Rechner gleichzeitig nutzen: Hängt das Funkgerät am Pi, steht es WSJT-X am PC nicht zur Verfügung.

Bei Abgriffen am Kopfhörer- oder Lautsprecherausgang den Lautstärkeregler am Funkgerät einmal einstellen und dann stehen lassen. Die AGC im Mixer gleicht kleinere Unterschiede aus.

## Hardware

- Raspberry Pi 4 (Pi 5 geht auch, Zero 2 W mit grösserer Blockgrösse)
- Behringer **UMC404HD**: 4 Line-Eingänge, 4 Ausgänge, 48 kHz
  - Regler **MIX** ganz auf **PLAYBACK**, sonst hört man die Eingänge zusätzlich direkt und ungefiltert.
  - Kanal 1 und 2: Schalter **LINE/INST** auf LINE.
  - Eingangsregler so stellen, dass die Spitzen in der Oberfläche (EINGÄNGE) bei etwa −18 dBFS liegen und nie rot werden.
  - Lautsprecher an MAIN OUT bzw. Ausgang 1/2. Prüfen, welche Ausgänge der Kopfhörerausgang des UMC404HD wiedergibt. Gibt er 1/2 wieder, die Kopfhörer-Ausgänge mit `--phones` anders legen oder einen separaten Kopfhörerverstärker an 3/4 hängen.
- 4 NF-Übertrager 1:1, Ferrite auf allen Kabeln

## Funktionen

### Setup (Knopf SETUP oder Doppelklick auf einen Kanalnamen)

Pro Kanal, gespeichert auf dem Pi:

- **Name** (bis 12 Zeichen), erscheint überall in der Oberfläche
- **Farbe**: Lime, Petrol, Orange oder Pink. Kanalzug, Eingangszeile, Spektrum und Detailkarten erscheinen in dieser Farbe. Alles Allgemeine (Kopf, Setup, Master) ist Petrol.
- **Quelle**: ein Eingang des UMC404HD oder ein **USB-Audiogerät** (z. B. ein Funkgerät per USB am Pi) mit Kanalwahl. Der Status zeigt, ob die Quelle läuft. **GERÄTE NEU SUCHEN** nach dem Einstecken eines Geräts.

Ein USB-Funkgerät hat seinen eigenen Takt (einige 10 ppm Abweichung zum UMC404HD). Ein Puffer mit Regelung gleicht das aus, indem er das Lesetempo um bis zu ±0,5 % anpasst. Die Tonhöhe ändert sich dabei unhörbar wenig, es gibt keine Aussetzer oder Knackser. Das UMC404HD bleibt der Takt für alles und liefert die Ausgänge. Wird ein USB-Gerät abgezogen, wird nur sein Kanal still. Die Geräte werden mit ihrem Namen ohne ALSA-Nummer (`hw:3,0`) gespeichert, damit die Zuordnung nach einem Neustart oder nach Umstecken erhalten bleibt. USB-Quellen müssen 48 kHz können (bei Funkgeräten üblich).

### Mischfunktionen pro Kanal

| Funktion | Umsetzung |
|---|---|
| Lautstärke | Fader −∞ bis +10 dB, Doppelklick = 0 dB, Mausrad in 0,5-dB-Schritten |
| Pan | konstante Leistung (Mitte je −3 dB). Startwerte L60 · L20 · R20 · R60, damit sich die Geräte im Kopfhörer räumlich trennen |
| Mute / Solo | Sobald ein Kanal auf SOLO steht, hört man nur die Solo-Kanäle |
| Bandpass | Hochpass und Tiefpass, je Butterworth 8. Ordnung (48 dB/Okt). Flanken im Spektrum ziehen, Mitte ziehen verschiebt den Durchlass, Mausrad ändert die Breite |
| Voreinstellungen | **SSB** 250–2800 Hz · **CW** 450–950 Hz · **DIGI** 100–3200 Hz, dazu passende AGC-Regelzeit |
| Notch | einstellbare Kerbe 100–3900 Hz, Güte 1–40. Doppelklick auf einen Pfeifton im Spektrum setzt sie |
| AGC | Spitzenwert-Detektor nach dem Filter, Zielpegel, maximale Verstärkung, Schwelle (darunter bleibt die Verstärkung stehen, damit Rauschen in Pausen nicht hochgezogen wird), FAST 150 ms / 30 dB/s oder SLOW 800 ms / 8 dB/s |
| Trim | ±20 dB Eingangsabgleich |
| TX-MUTE | Stummschalten beim Senden: **AUS**, **EIGEN** (wenn dieses Funkgerät sendet) oder **ALLE** (sobald irgendein Funkgerät sendet, Standard). Den Sendezustand meldet der Shack-Server, siehe unten |
| Anzeigen | Eingangspegel, Pegel nach Fader, AGC-Verstärkung, Mini-Spektrum, grosses Spektrum vor und nach dem Filter mit Filterkurve |

Master: getrennte Pegel für Lautsprecher (Ausgänge 1/2) und Kopfhörer (3/4), jeweils ein/aus, MONO, MUTE ALL, Limiter bei −1 dBFS mit 1 Block Vorschau.

Alle Verstärkungen werden pro Block berechnet und innerhalb des Blocks interpoliert, deshalb klicken Fader, Mute und Pan nicht. Die Einstellungen speichert der Pi 3 Sekunden nach der letzten Änderung.

## Weboberfläche (`web/index.html`)

- Oben vier Kanalzüge und der Master, darunter das grosse Spektrum des gewählten Kanals (Klick auf einen Kanalzug oder die Namen über dem Spektrum), rechts die Eingangspegel mit Trim und TX-MUTE, unten Bandpass, Notch und AGC des gewählten Kanals.
- Doppelklick auf einen Kanalnamen öffnet das Setup.
- Allgemeine Elemente in Petrol, jeder Kanal in seiner gewählten Farbe (Lime, Petrol, Orange, Pink). Oben links das SHACK-SERVER-Logo.
- Ohne Backend läuft die Seite im **DEMO**-Modus mit simulierten Signalen.
- Läuft auf Handy und Tablet, die Fader lassen sich mit dem Finger ziehen.

### System, Update und Ausschalten

Das Feld **SYSTEM** unten auf der Seite zeigt:
- **CPU, RAM und Temperatur** des Pi, alle 2 Sekunden aktualisiert
- **Stromversorgung**: Meldet der Pi Unterspannung, ist das Netzteil zu schwach. Das ist die häufigste Ursache für xruns. Das UMC404HD zieht seinen Strom über USB vom Pi, also ein kräftiges Netzteil verwenden (Pi 4: offizielles 5,1 V / 3 A).
- **Software-Update** wie beim SHACK-SERVER: *Prüfen* holt die Liste neuer Änderungen von GitHub, *Jetzt aktualisieren* spielt sie ein, prüft die neue Version mit den Tests und startet den Dienst neu. Schlagen die Tests fehl, bleibt die alte Version. Die Seite lädt danach von selbst neu. Protokoll: `/var/lib/audiomix/update.log`.
- **Neustart und Ausschalten**, jeweils mit zweitem Tippen zur Bestätigung. Vor dem Ausstecken immer ausschalten, das schont die SD-Karte.

Dafür ist `/opt/audiomix` eine Git-Kopie dieses Repos. Eine sudo-Regel (`deploy/sudoers-audiomix`) erlaubt dem Dienst genau drei Befehle: `systemctl reboot`, `systemctl poweroff` und das Starten von `audiomix-update.service`.

### WebSocket-Protokoll (`/ws`, JSON)

Server → Client
- `{type:"state", state:{master:{...}, ch:[4×{...}]}, info:{mode, device, fs, block, outputs, main, devices, src_status}, tx:[4], modes:{...}}`
- `{type:"set", path, value}`: Änderung durch einen anderen Client
- `{type:"meters", in:[4], out:[4], agc:[4], L, R, limit, tx:[4], xruns}`: Pegel in dBFS, 20 Hz
- `{type:"spectrum", pre:[4][256], post:[4][256]}`: ganze dB, Bins linear von 0 bis 4000 Hz, 10 Hz
- `{type:"sys", cpu, mem_used, mem_total, temp, power, uptime}`: alle 2 s
- `{type:"update", available, behind, commits, running, lastRun, log, version}` und `{type:"notice", ok, message}`

Client → Server
- `{type:"hello"}`
- `{type:"rescan"}`: Audiogeräte neu suchen
- `{type:"update_check"}`, `{type:"update_run"}`, `{type:"power", action:"reboot"|"poweroff"}`
- `{type:"set", path:"ch.0.vol", value:-6}`. Pfade: `master.spk|phones|spk_on|phones_on|mono|mute`, `ch.N.trim|vol|pan|mute|solo|txmute|name|mode|color`, `ch.N.src.dev|in` (dev leer = Interface), `ch.N.bp.on|lo|hi`, `ch.N.notch.on|f|q`, `ch.N.agc.on|target|maxgain|thr|speed` (N = 0…3)
- `{type:"tx", ch:0, on:true}`

### Stummschalten beim Senden (Shack-Server)

Der SHACK-SERVER liest per CAT, welches Funkgerät gerade sendet. Er liest bei allen eingerichteten Geräten, nicht nur beim aktiven, und meldet das dem Mixer. Einrichtung im Shack-Server unter **Settings → Audio mixer**:

1. **Report the transmit state to the audio mixer** ankreuzen
2. Adresse `audiomix.local` (oder die IP des Mixers), Port 8080, **Test**
3. Bei jedem Transceiver den Mixer-Kanal wählen, **Save**

Nur der Shack-Server muss den Mixer kennen, der Mixer wartet nur auf Meldungen. Welche Kanäle stumm werden, legt TX-MUTE pro Kanal fest (Feld EINGÄNGE). In der Praxis ist **ALLE** meist richtig, denn das eigene Funkgerät schaltet seinen Empfänger beim Senden meist selbst stumm, die anderen Empfänger im Shack hören das starke eigene Signal aber laut.

Der Shack-Server fragt den Sendezustand etwa fünfmal pro Sekunde ab. Die ersten 0,2–0,4 s einer Sendung können noch hörbar sein. Er wiederholt die Meldung alle 2 s. Bleibt sie 10 s aus (Shack-Server aus, Netz weg), hebt der Mixer die Stummschaltung selbst auf.

### HTTP-Schnittstelle

```
GET /api/state                aktueller Zustand (JSON)
GET /api/tx?all=0,1,0,0       Sendezustand aller vier Funkgeräte (so meldet der Shack-Server)
GET /api/tx?ch=1&on=1         Funkgerät 1 sendet   (ch = 1..4)
GET /api/tx?ch=1&on=0         Funkgerät 1 empfängt
```

Ein gemeldetes Senden gilt 10 s und muss vorher erneut gemeldet werden. Zum Testen: `curl -s "http://audiomix.local:8080/api/tx?ch=1&on=1"` oder TX am Kanalzug anklicken.

## Backend (`backend/`)

Das Backend ist ein einziges Python-Programm. Die Audio-Kette rechnet mit numpy/scipy, Webserver und WebSocket nutzen nur die Standardbibliothek, die Soundkarte läuft über `sounddevice` (PortAudio). Fehlt das Interface oder wird es abgezogen, läuft die Oberfläche weiter (Anzeige **KEIN AUDIO**), und der Pi sucht alle 5 Sekunden neu.

| Datei | Inhalt |
|---|---|
| `audiomix/dsp.py` | Mixer: Filter, AGC, Pan, Summe, Limiter, Pegel und Spektren |
| `audiomix/server.py` | HTTP, WebSocket, `/api/…`, Speichern des Zustands |
| `audiomix/__main__.py` | Start, Haupt-Interface und USB-Quellen, Zuordnung der Ein- und Ausgänge |
| `audiomix/usbsrc.py` | Puffer mit Taktausgleich für USB-Quellen |
| `audiomix/system.py` | CPU, RAM, Temperatur, Unterspannung, Software-Update, Neustart/Ausschalten |
| `audiomix/simsource.py` | Testsignale: SSB, CW (Morse mit QSB), FT8-ähnliche 8-FSK, SSB mit Träger |
| `tests/test_mixer.py` | Offline-Tests: Limiter, Pan, Bandpass, Notch, AGC, Mute/Solo/TX (inkl. Ablauf und HTTP-Schnittstelle), Ausgänge, Eingabeprüfung, Taktausgleich ±150 ppm, Geräteverwaltung mit nachgebautem Interface |

Blockgrösse `auto`: 256 Samples auf Pi 4/5 (5,3 ms), 512 auf Zero 2 W/Pi 3. Beim Empfang stören einige Millisekunden Latenz nicht, dafür gibt es viel Reserve gegen Aussetzer.

## Fertiges Image (empfohlen)

Das Image `audiomix-<version>-arm64.img.xz` basiert auf Raspberry Pi OS Lite (64 Bit). Es wird im separaten Repo [4Channel-SDR-Audiomixer--image](https://github.com/cgraf63/4Channel-SDR-Audiomixer--image) gebaut und liegt dort unter **Releases**. Beim Bau klont es dieses Repo nach `/opt/audiomix` und installiert über `deploy/install.sh --image`. Spätere Updates kommen deshalb direkt über **SYSTEM → Software-Update** in der Oberfläche. Ein neues Image braucht es nur für Änderungen am System selbst (WLAN-Einrichtung, Basis-OS).

### Erster Start

1. Das Image mit dem **Raspberry Pi Imager** schreiben (*Eigenes Image verwenden*). Anpassungen im Imager sind nicht nötig, das WLAN richtest du per Hotspot ein.
2. Die Karte einstecken, das UMC404HD per USB anschliessen und den Pi einschalten. Der erste Start dauert 1–2 Minuten.
3. Netzwerk:
   - **Mit Kabel** direkt weiter zu Schritt 4.
   - **Ohne Kabel** erscheint nach etwa 1,5 Minuten das WLAN **AUDIOMIX-Setup**. Mit dem Handy verbinden, die Einrichtungsseite öffnet sich (sonst `http://10.42.0.1` öffnen). Dort dein WLAN wählen, das Passwort eingeben und auf *Verbinden* tippen.
4. Im Browser **http://audiomix.local:8080/** öffnen.

**Ohne WLAN (portabel, Fieldday):** Ist kein bekanntes WLAN erreichbar, bleibt der Hotspot **AUDIOMIX-Setup** offen. Der Mixer läuft in jedem Fall weiter. Über den Hotspot erreichst du die Oberfläche unter `http://10.42.0.1:8080/`.

**Verhalten später:** Der Hotspot öffnet nur, wenn kein Netzwerk da ist. Mit gespeichertem WLAN wartet der Pi nach dem Start 3 Minuten, etwa weil der Router nach einem Stromausfall noch startet. Fällt das WLAN im Betrieb länger als 3 Minuten aus, öffnet der Hotspot wieder.

**Fehlersuche ohne Bildschirm:** Die WLAN-Einrichtung schreibt `audiomix-log.txt` auf die Boot-Partition.

**WLAN-Stromsparen** ist im Image abgeschaltet (`wifi-powersave-off.conf`), sonst reagiert der Pi im WLAN nur sporadisch.

**Service-Zugang (SSH):** SSH ist aus. Auf der Boot-Partition eine Datei `audiomix-access.txt` anlegen:

```
user=admin
password=MeinGeheimnis123
```

Beim nächsten Start legt der Pi den Benutzer an (mit sudo), schaltet SSH ein und löscht die Datei. Danach: `ssh admin@audiomix.local`.

### Installation auf einem bestehenden Pi

```bash
git clone https://github.com/cgraf63/4Channel-SDR-Audiomixer.git
cd 4Channel-SDR-Audiomixer
sudo ./deploy/install.sh
```

Das Skript installiert die Pakete, legt den Benutzer `audiomix` an, legt in `/opt/audiomix` eine Git-Kopie an (für das Update aus der Oberfläche), richtet Dienste und sudo-Regel ein und startet den Dienst.

- Einstellungen: `/etc/default/audiomix` (Haupt-Interface, Ausgänge, Blockgrösse, Port), danach `sudo systemctl restart audiomix`
- Audiogeräte anzeigen: `cd /opt/audiomix/backend && sudo -u audiomix ../venv/bin/python -m audiomix --list-devices`
- Log: `journalctl -u audiomix -f`
- Empfohlen ist Raspberry Pi OS **Lite**. Läuft PipeWire/PulseAudio, belegt es die Soundkarte möglicherweise.
- Die Schriften lädt die Seite aus dem Netz. Ohne Internet erscheinen Ersatzschriften, die Funktion ist dieselbe.

### Ohne Soundkarte testen (PC oder Pi)

```bash
cd backend
python3 -m audiomix --simulate --port 8080      # Testsignale, http://localhost:8080/
python3 -m tests.test_mixer                     # Offline-Tests
```

## Status

- [x] Mixer-Kette: Bandpass, Notch, AGC, Fader, Pan, Mute/Solo, Limiter, zwei Ausgangspaare
- [x] Weboberfläche mit Spektren und vier Farbschemata, Demo-Modus
- [x] Server mit WebSocket und HTTP-Schnittstelle für den Sendezustand
- [x] systemd-Dienst, Installationsskript, Image mit WLAN-Einrichtung per Hotspot (separates Repo)
- [x] Systemanzeige (CPU, RAM, Temperatur, Unterspannung), Software-Update, Neustart/Ausschalten
- [x] Setup: Name, Farbe und Quelle pro Kanal, USB-Funkgeräte mit Taktausgleich
- [ ] Klären: fester Pegel an ACC1 des RGO One, passende Buchse am FTX-1
- [ ] Prüfen: Bluetooth-Empfang (FTX-1 mit BU-6, Xiegu X6100) als weitere Quelle
- [ ] Test auf dem Pi mit UMC404HD und den vier Funkgeräten, Feinabstimmung der Voreinstellungen
- [x] Stummschalten beim Senden: TX-MUTE aus/eigen/alle, Herzschlag, Meldung vom Shack-Server (im SHACK-SERVER integriert)
- [ ] Stummschalten beim Senden mit den echten Funkgeräten testen
- [ ] Mitschnitt

## Lizenz

MIT, siehe [LICENSE](LICENSE).
