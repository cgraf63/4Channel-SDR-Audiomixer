# SHACK AUDIO MIXER (4 channels, receive)

Mixes the receive audio of four transceivers to speakers and headphones. Part of the SHACK-SERVER family. A Raspberry Pi 4 runs bandpass, notch and AGC for every channel. The mixer is operated through a web interface in the SHACK-SERVER style.

📄 **Quick start, one A4 page:** [English](docs/quickstart/AUDIOMIX_QuickStart_EN.pdf) · [Deutsch](docs/quickstart/AUDIOMIX_Kurzanleitung_DE.pdf). Source and layout: `docs/quickstart/quickstart.py` (`python3 docs/quickstart/quickstart.py` rebuilds both PDFs; needs playwright + Chromium).

![Web interface](docs/screenshot.png)

## Signal path

```
FTDX10  DATA OUT (RTTY/DATA, pin 5) ──isolation tf──> UMC404HD IN 1 ─┐
RGO One ACC1 / speaker output       ──isolation tf──> UMC404HD IN 2 ─┤
FTX-1   fixed level / headphones    ──isolation tf──> UMC404HD IN 3 ─┼─USB─> Raspberry Pi 4 ─USB─> UMC404HD
QMX+    headphones                  ──isolation tf──> UMC404HD IN 4 ─┘                         ├─ OUT 1/2: speakers
                                                                                               └─ OUT 3/4: headphones
```

- The mixer only listens. It has no connection to PTT or CAT of the transceivers.
- The microphone stays separate on purpose: the MIC-VOICE-PROCESSOR runs on a Pi of its own and feeds only the main transceiver. The other transceivers have their own microphones. Receive and transmit cannot affect each other this way, not even through RF pickup or ground loops.
- The USB ports of the FTDX10 and the QMX+ stay free for the PC (WSJT-X).
- One 1:1 isolation transformer (audio transformer 600 Ω : 600 Ω) per input against hum loops. Secondary side balanced to tip/ring of the 6.3 mm jack.

### Audio tap per transceiver

| Channel | Transceiver | Tap | Level | Preset |
|---|---|---|---|---|
| 1 | FTDX10 | DATA OUT, pin 5 of the RTTY/DATA jack | fixed | SSB |
| 2 | RGO One | ACC1 or external speaker output | **open**: does ACC1 give a fixed level? | CW |
| 3 | FTX-1 | jack with fixed level, otherwise headphones | **open**: which jack? | DIGI |
| 4 | QMX+ | headphones (USB belongs to WSJT-X) | depends on the volume knob | SSB |

Instead of an analog input, any channel can also come from a **USB transceiver** connected to the Pi (see Setup). A USB audio device can only be used by one computer at a time, though: if the transceiver is connected to the Pi, WSJT-X on the PC cannot use it.

When tapping a headphone or speaker output, set the volume knob on the transceiver once and leave it there. The AGC in the mixer evens out smaller differences.

## Hardware

- Raspberry Pi 4 (Pi 5 works too, Zero 2 W with a larger block size)
- Behringer **UMC404HD**: 4 line inputs, 4 outputs, 48 kHz
  - Turn the **MIX** knob fully to **PLAYBACK**, otherwise you also hear the inputs directly and unfiltered.
  - Channels 1 and 2: **LINE/INST** switch to LINE.
  - Set the input gain so that the peaks in the web interface (INPUTS) sit around −18 dBFS and never turn red.
  - Speakers on MAIN OUT or output 1/2. Check which outputs the headphone jack of the UMC404HD plays. If it plays 1/2, move the headphone outputs with `--phones` or connect a separate headphone amplifier to 3/4.
- 4 audio transformers 1:1, ferrites on all cables

## Features

### Setup (SETUP button or double-click on a channel name)

Per channel, saved on the Pi:

- **Name** (up to 12 characters), shown everywhere in the interface
- **Color**: lime, petrol, orange or pink. Channel strip, input row, spectrum and detail cards use this color. Everything general (header, setup, master) is petrol.
- **Source**: an input of the UMC404HD or a **USB audio device** (e.g. a transceiver connected to the Pi by USB) with channel selection. The status shows whether the source is running. **RESCAN DEVICES** after plugging in a device.

A USB transceiver has its own clock (some 10 ppm off the UMC404HD). A buffer with a control loop compensates by adjusting the read rate by up to ±0.5 %. The pitch changes by an inaudible amount, and there are no dropouts or clicks. The UMC404HD stays the clock for everything and drives the outputs. If a USB device is unplugged, only its channel goes quiet. Devices are stored by name without the ALSA number (`hw:3,0`), so the assignment survives a reboot or replugging. USB sources must support 48 kHz (usual for transceivers).

### Mixing per channel

| Function | Implementation |
|---|---|
| Volume | fader −∞ to +10 dB, double-click = 0 dB, scroll wheel in 0.5 dB steps |
| Pan | constant power (center −3 dB each side). Defaults L60 · L20 · R20 · R60, so the transceivers are spread out in the headphones |
| Mute / Solo | as soon as a channel is on SOLO, only the solo channels are heard |
| Bandpass | high-pass and low-pass, each Butterworth 8th order (48 dB/oct). Drag the edges in the spectrum, drag the middle to shift the passband, scroll wheel changes the width |
| Presets | **SSB** 250–2800 Hz · **CW** 450–950 Hz · **DIGI** 100–3200 Hz, with a matching AGC speed |
| Notch | adjustable notch 100–3900 Hz, Q 1–40. Double-click on a whistle in the spectrum to set it |
| AGC | peak detector after the filter, target level, max gain, threshold (below it the gain holds, so noise in pauses is not pulled up), FAST 150 ms / 30 dB/s or SLOW 800 ms / 8 dB/s |
| Trim | ±20 dB input adjustment |
| TX-MUTE | mute while transmitting: **OFF**, **OWN** (when this transceiver transmits) or **ANY** (as soon as any transceiver transmits, default). SHACK-SERVER reports the transmit state, see below |
| Displays | input level, level after fader, AGC gain, mini spectrum, large spectrum before and after the filter with filter curve |

Master: separate levels for speakers (outputs 1/2) and headphones (3/4), each on/off, MONO, MUTE ALL, limiter at −1 dBFS with 1 block lookahead.

All gains are calculated per block and interpolated within the block, so faders, mute and pan do not click. The Pi saves the settings 3 seconds after the last change.

## Web interface (`web/index.html`)

- At the top four channel strips and the master, below the large spectrum of the selected channel (click a channel strip or the names above the spectrum), on the right the input levels with trim and TX-MUTE, at the bottom bandpass, notch and AGC of the selected channel.
- Double-click on a channel name opens the setup.
- General elements in petrol, every channel in its chosen color (lime, petrol, orange, pink). SHACK-SERVER logo top left.
- Without a backend the page runs in **DEMO** mode with simulated signals.
- Works on phones and tablets, the faders can be dragged with a finger.

### System, update and shutdown

The **SYSTEM** panel at the bottom of the page shows:
- **CPU, RAM and temperature** of the Pi, updated every 2 seconds
- **Power supply**: if the Pi reports undervoltage, the power supply is too weak. This is the most common cause of xruns. The UMC404HD draws its power from the Pi over USB, so use a strong power supply (Pi 4: official 5.1 V / 3 A).
- **Software update** like on SHACK-SERVER: *CHECK* fetches the list of new changes from GitHub, *UPDATE NOW* installs them, tests the new version and restarts the service. If the tests fail, the old version stays. The page then reloads by itself. Log: `/var/lib/audiomix/update.log`.
- **Reboot and shut down**, each confirmed with a second tap. Always shut down before unplugging, it protects the SD card.
- **Service access (SSH)**: enter a user name and password, *ENABLE SSH* creates the user with sudo rights and switches SSH on (`ssh admin@audiomix.local`). This works only as long as the Pi has no user with sudo rights yet, so nobody on the network can take over an existing access; later the password is changed over SSH with `passwd`. If a user already exists (e.g. created with the Raspberry Pi Imager), the panel only offers *SWITCH SSH ON*.

For this, `/opt/audiomix` is a git checkout of this repo. A sudo rule (`deploy/sudoers-audiomix`) allows the service exactly these commands: `systemctl reboot`, `systemctl poweroff`, starting `audiomix-update.service` and `/usr/local/sbin/audiomix-ssh` (status, enable, setup; the helper refuses setup once a sudo user exists).

### WebSocket protocol (`/ws`, JSON)

Server → client
- `{type:"state", state:{master:{...}, ch:[4×{...}]}, info:{mode, device, fs, block, outputs, main, devices, src_status, version}, tx:[4], modes:{...}}`
- `{type:"set", path, value}`: change made by another client
- `{type:"meters", in:[4], out:[4], agc:[4], L, R, limit, tx:[4], xruns}`: levels in dBFS, 20 Hz
- `{type:"spectrum", pre:[4][256], post:[4][256]}`: whole dB, bins linear from 0 to 4000 Hz, 10 Hz
- `{type:"sys", cpu, mem_used, mem_total, temp, power, uptime}`: every 2 s
- `{type:"update", available, behind, commits, running, lastRun, log, version}` and `{type:"notice", ok, message}`

Client → server
- `{type:"hello"}`: answered with `state` (plus `sys` and `update`); `meters`, `spectrum` and `sys` only flow after `hello`
- `{type:"hello", lite:true}`: for control surfaces such as the [remote console](https://github.com/cgraf63/AudioMixer-RemoteConsole). Only `state`, `set`, `tx` and `notice`, no meters, spectra or system values
- `{type:"hello", lite:true, view:{ch, bins}}` and later `{type:"view", ch, bins}`: for a control surface with a display (AUDIOMIX Knob). The mixer then sends `{type:"view", ch, spec:[bins dB], lvl:[4 dB], L, R}` 10 times a second: the spectrum after the filter of channel `ch` (0–3), squeezed to `bins` bars (8–80, maximum per group), plus the output levels. `ch:4` (master) sends levels only
- `{type:"rescan"}`: rescan audio devices
- `{type:"update_check"}`, `{type:"update_run"}`, `{type:"power", action:"reboot"|"poweroff"}`
- `{type:"ssh_status"}`, `{type:"ssh_setup", user, password}`, `{type:"ssh_enable"}`: answered with `{type:"ssh", available, configured, user, active, host}`
- `{type:"set", path:"ch.0.vol", value:-6}`. Paths: `master.spk|phones|spk_on|phones_on|mono|mute`, `ch.N.trim|vol|pan|mute|solo|txmute|name|mode|color`, `ch.N.src.dev|in` (empty dev = interface), `ch.N.bp.on|lo|hi`, `ch.N.notch.on|f|q`, `ch.N.agc.on|target|maxgain|thr|speed` (N = 0…3)
- `{type:"tx", ch:0, on:true}`

### Mute while transmitting (SHACK-SERVER)

SHACK-SERVER reads via CAT which transceiver is transmitting. It does so for every configured transceiver, not only the active one, and reports it to the mixer. Set it up in SHACK-SERVER under **Settings → Audio mixer**:

1. Tick **Report the transmit state to the audio mixer**
2. Address `audiomix.local` (or the IP of the mixer), port 8080, **Test**
3. Choose the mixer channel for every transceiver, **Save**

Only SHACK-SERVER needs to know the mixer, the mixer just waits for reports. Which channels go quiet is set per channel with TX-MUTE (INPUTS panel). In practice **ANY** is usually right: the transmitting transceiver mostly mutes its own receiver anyway, but the other receivers in the shack hear the strong own signal loudly.

SHACK-SERVER polls the transmit state about five times per second. The first 0.2–0.4 s of a transmission may still be audible. It repeats the report every 2 s. If it stops for 10 s (SHACK-SERVER off, network down), the mixer releases the mute by itself.

### HTTP interface

```
GET /api/state                current state (JSON)
GET /api/tx?all=0,1,0,0       transmit state of all four transceivers (this is what SHACK-SERVER sends)
GET /api/tx?ch=1&on=1         transceiver 1 transmits   (ch = 1..4)
GET /api/tx?ch=1&on=0         transceiver 1 receives
```

A reported transmission is valid for 10 s and must be reported again before then. To test: `curl -s "http://audiomix.local:8080/api/tx?ch=1&on=1"` or click TX on a channel strip.

## Backend (`backend/`)

The backend is a single Python program. The audio chain uses numpy/scipy, web server and WebSocket use only the standard library, the sound card runs through `sounddevice` (PortAudio). If the interface is missing or unplugged, the web interface keeps running (shows **NO AUDIO**), and the Pi looks for it again every 5 seconds.

| File | Content |
|---|---|
| `audiomix/dsp.py` | mixer: filters, AGC, pan, sum, limiter, levels and spectra |
| `audiomix/server.py` | HTTP, WebSocket, `/api/…`, saving the state |
| `audiomix/__main__.py` | start, main interface and USB sources, routing of inputs and outputs |
| `audiomix/usbsrc.py` | buffer with clock compensation for USB sources |
| `audiomix/system.py` | CPU, RAM, temperature, undervoltage, software update, reboot/shutdown, SSH access |
| `audiomix/remote.py` | [remote console](https://github.com/cgraf63/AudioMixer-RemoteConsole) over USB: same JSON messages as the WebSocket, one per line |
| `audiomix/simsource.py` | test signals: SSB, CW (Morse with QSB), FT8-like 8-FSK, SSB with carrier |
| `tests/test_mixer.py` | offline tests: limiter, pan, bandpass, notch, AGC, mute/solo/TX (incl. timeout and HTTP interface), outputs, input validation, clock compensation ±150 ppm, lite WebSocket and USB remote console, device handling with a simulated interface, system values and update check |

Block size `auto`: 256 samples on Pi 4/5 (5.3 ms), 512 on Zero 2 W/Pi 3. A few milliseconds of latency do not matter for receive audio, and there is plenty of headroom against dropouts.

### Remote console over USB

The [AUDIOMIX Remote Console](https://github.com/cgraf63/AudioMixer-RemoteConsole) (faders, pan pots, mute buttons on an ESP32-S3) plugs into a USB port of the mixer Pi, which also powers it; no WiFi needed. With `--remote auto` (default) the mixer looks every 3 seconds for the console's serial chip (WCH CH343, USB ID `1a86:55d3`) or the ESP32-S3's own USB port of the Knob (`303a:1001`). It writes nothing to a port until the console has said `hello`, so other serial devices such as transceiver CAT ports stay untouched. If another device with the same chip is connected to this Pi, give the console's port explicitly (`--remote /dev/serial/by-id/…`), or `--remote off` to switch it off. The service user needs the `dialout` group; install and update set it.

Code comments and log messages of the backend are in German.

## Ready-made image (recommended)

The image `audiomix-<version>-arm64.img.xz` is based on Raspberry Pi OS Lite (64 bit). It is built in the separate repo [4Channel-SDR-Audiomixer--image](https://github.com/cgraf63/4Channel-SDR-Audiomixer--image) and published there under **Releases**. The build clones this repo to `/opt/audiomix` and installs it with `deploy/install.sh --image`. Later updates therefore come directly through **SYSTEM → Software update** in the web interface. A new image is only needed for changes to the system itself (WiFi setup, base OS).

### First start

1. Write the image with the **Raspberry Pi Imager** (*Use custom*). No customisation in the Imager is needed, the WiFi is set up through the hotspot.
2. Insert the card, connect the UMC404HD by USB and power up the Pi. The first start takes 1–2 minutes.
3. Network:
   - **With a cable** go straight to step 4.
   - **Without a cable** the WiFi **AUDIOMIX-Setup** appears after about 1.5 minutes. Connect with your phone, the setup page opens (otherwise open `http://10.42.0.1`). Choose your WiFi, enter the password and tap *Connect*.
4. Open **http://audiomix.local:8080/** in the browser.

**Without WiFi (portable, field day):** if no known WiFi is in range, the hotspot **AUDIOMIX-Setup** stays open. The mixer keeps running in any case. Through the hotspot the web interface is at `http://10.42.0.1:8080/`.

**Later:** the hotspot only opens when there is no network. With a saved WiFi the Pi waits 3 minutes after booting, e.g. because the router is still starting after a power cut. If the WiFi drops for more than 3 minutes during operation, the hotspot opens again.

**Troubleshooting without a screen:** the WiFi setup writes `audiomix-log.txt` to the boot partition.

**WiFi power saving** is switched off in the image (`wifi-powersave-off.conf`), otherwise the Pi only responds sporadically over WiFi.

**Service access (SSH):** set it up in the web interface under **SYSTEM → SERVICE ACCESS (SSH)** (user name and password, possible once). Alternatively create a file `audiomix-access.txt` on the boot partition:

```
user=admin
password=MySecret123
```

On the next start the Pi creates the user (with sudo), switches SSH on and deletes the file. Then: `ssh admin@audiomix.local`.

### Installing on an existing Pi

```bash
git clone https://github.com/cgraf63/4Channel-SDR-Audiomixer.git
cd 4Channel-SDR-Audiomixer
sudo ./deploy/install.sh
```

The script installs the packages, creates the user `audiomix`, sets up a git checkout in `/opt/audiomix` (for the update from the web interface), installs the services and the sudo rule and starts the service.

- Settings: `/etc/default/audiomix` (main interface, outputs, block size, port), then `sudo systemctl restart audiomix`
- List audio devices: `cd /opt/audiomix/backend && sudo -u audiomix ../venv/bin/python -m audiomix --list-devices`
- Log: `journalctl -u audiomix -f`
- Raspberry Pi OS **Lite** is recommended. If PipeWire/PulseAudio is running, it may grab the sound card.
- The page loads its fonts from the internet. Without internet, fallback fonts are used, everything else works the same.

### Testing without a sound card (PC or Pi)

```bash
cd backend
python3 -m audiomix --simulate --port 8080      # test signals, http://localhost:8080/
python3 -m tests.test_mixer                     # offline tests
```

## Status

- [x] Mixer chain: bandpass, notch, AGC, fader, pan, mute/solo, limiter, two output pairs
- [x] Web interface with spectra and four colors, demo mode, English
- [x] Server with WebSocket and HTTP interface for the transmit state
- [x] systemd service, install script, image with WiFi setup through a hotspot (separate repo)
- [x] System display (CPU, RAM, temperature, undervoltage), software update, reboot/shutdown
- [x] Setup: name, color and source per channel, USB transceivers with clock compensation
- [x] Mute while transmitting: TX-MUTE off/own/any, heartbeat, reports from SHACK-SERVER (integrated in SHACK-SERVER)
- [x] Quick start (PDF, English and German)
- [x] Remote console: lite WebSocket mode, USB link (console in a separate repo)
- [ ] Clarify: fixed level on ACC1 of the RGO One, which jack on the FTX-1
- [ ] Check: Bluetooth receive (FTX-1 with BU-6, Xiegu X6100) as another source
- [ ] Test on the Pi with the UMC404HD and the four transceivers, fine-tune the presets
- [ ] Test mute while transmitting with the real transceivers
- [ ] Recording

## License

MIT, see [LICENSE](LICENSE).
