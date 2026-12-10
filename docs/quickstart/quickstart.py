#!/usr/bin/env python3
"""
SHACK AUDIO MIXER quick start (one A4 page): from the ready-made image to
mixing four receivers. Layout after the YAESU-REMOTE / SHACK-SERVER quick start.

    python3 docs/quickstart/quickstart.py
        -> docs/quickstart/AUDIOMIX_QuickStart_EN.pdf
           docs/quickstart/AUDIOMIX_Kurzanleitung_DE.pdf

Needs: Python package playwright + Chromium (python -m playwright
install chromium); font "Inter" if installed (else Helvetica / Arial).
Text in TEXT, layout in CSS - both languages from one template.
"""

import html
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent

PRODUCT = "SHACK AUDIO MIXER"
URL = "github.com/cgraf63/4Channel-SDR-Audiomixer"

TEXT = {
    "en": {
        "file": "AUDIOMIX_QuickStart_EN.pdf",
        "title": "Quick start",
        "subtitle": "Four receivers on speakers and headphones – ready in 15 minutes",
        "need_title": "You need",
        "need": [
            "<b>Raspberry Pi 4</b> (also Pi 5)",
            "<b>Power supply</b> 5.1 V / 3 A USB-C (also powers the UMC404HD)",
            "<b>microSD card</b> 16 GB or more (A1 / A2)",
            "<b>Behringer UMC404HD</b> with its USB cable",
            "one <b>1:1 audio transformer</b> per transceiver",
            "the image <b>audiomix-x.y.z-arm64.img.xz</b>",
            "a <b>phone</b> for the WiFi",
        ],
        "wire_title": "Wiring the UMC404HD",
        "wire_rows": [
            ("IN 1–4", "transceivers 1–4, each via its 600 Ω : 600 Ω transformer"),
            ("OUT 1/2", "speakers"),
            ("OUT 3/4", "headphones"),
            ("USB", "Raspberry Pi"),
        ],
        "wire_labels": ("TRX", "transformers", "speakers", "headphones"),
        "wire_note": "Front: <b>MIX</b> fully to <b>PLAYBACK</b>, channels 1/2 to <b>LINE</b>. "
                     "Otherwise you also hear the inputs unfiltered.",
        "steps": [
            ("Write the card",
             "Open the <b>Raspberry Pi Imager</b> → choose the model → operating system: "
             "<b>Use custom</b> → choose the <b>.img.xz</b> → storage → <b>Write</b>. "
             "No customisation (WiFi, user) needed – the mixer does that itself."),
            ("Connect and power on",
             "Card into the Pi, wire the UMC404HD as shown on the right and plug its USB cable into the Pi. "
             "Then power the Pi. The first start takes 1–2 minutes."),
            ("WiFi",
             "<b>With a network cable</b> nothing to do.<br>"
             "<b>Without a cable</b> the WiFi <b>AUDIOMIX-Setup</b> appears after about 1.5 minutes. Join it with "
             "your phone, the setup page opens (otherwise <b>http://10.42.0.1</b>): your WiFi, password, "
             "<b>Connect</b>."),
            ("Open the mixer",
             "In a browser (PC, tablet or phone in the same network):"
             "<span class='url'>http://audiomix.local:8080</span>"
             "Turn up one transceiver at a time and set the gain knob on the UMC404HD so that the peaks under "
             "<b>INPUTS</b> sit around <b>−18 dBFS</b>. Under <b>SETUP</b> give every channel its name and color."),
            ("Mixing – and always up to date",
             "Per channel: fader, pan, mute/solo, presets <b>SSB / CW / DIGI</b>, notch (double-click a whistle "
             "in the spectrum) and AGC. New version: <b>SYSTEM → CHECK → UPDATE NOW</b>. "
             "Mute while transmitting: in SHACK-SERVER under <b>Settings → Audio mixer</b>."),
        ],
        "help_title": "If something does not work",
        "help": [
            ("audiomix.local does not open (often on Android)",
             "Look up the IP of “audiomix” in your router: <b>http://&lt;IP&gt;:8080</b>."),
            ("The setup WiFi comes back",
             "Wrong password or network out of range – join it again and retry."),
            ("NO AUDIO at the top right",
             "Check the USB cable to the UMC404HD. Undervoltage under <b>SYSTEM → POWER SUPPLY</b>: "
             "power supply too weak."),
            ("Hum or crackling",
             "Every transceiver through its own transformer, ferrites on the cables."),
            ("Before unplugging",
             "Always <b>SYSTEM → SHUT DOWN</b> first, until the green LED stops blinking."),
            ("Service access (SSH)",
             "File <b>audiomix-access.txt</b> with <i>user=admin</i> and <i>password=…</i> on the "
             "<b>bootfs</b> partition – read at boot, then deleted."),
        ],
        "more": "More:",
    },
    "de": {
        "file": "AUDIOMIX_Kurzanleitung_DE.pdf",
        "title": "Kurzanleitung",
        "subtitle": "Vier Empfänger auf Lautsprecher und Kopfhörer – in 15 Minuten bereit",
        "need_title": "Du brauchst",
        "need": [
            "<b>Raspberry Pi 4</b> (auch Pi 5)",
            "<b>Netzteil</b> 5,1 V / 3 A USB-C (versorgt auch das UMC404HD)",
            "<b>microSD-Karte</b> ab 16 GB (A1 / A2)",
            "<b>Behringer UMC404HD</b> mit USB-Kabel",
            "<b>NF-Übertrager 1:1</b> pro Funkgerät",
            "das Image <b>audiomix-x.y.z-arm64.img.xz</b>",
            "ein <b>Handy</b> fürs WLAN",
        ],
        "wire_title": "Verkabelung",
        "wire_rows": [
            ("IN 1–4", "Funkgeräte 1–4, je über einen Übertrager 600 Ω : 600 Ω"),
            ("OUT 1/2", "Lautsprecher"),
            ("OUT 3/4", "Kopfhörer"),
            ("USB", "Raspberry Pi"),
        ],
        "wire_labels": ("TRX", "Übertrager", "Lautsprecher", "Kopfhörer"),
        "wire_note": "Vorne: <b>MIX</b> ganz auf <b>PLAYBACK</b>, Kanal 1/2 auf <b>LINE</b>. "
                     "Sonst hört man die Eingänge zusätzlich ungefiltert.",
        "steps": [
            ("Karte schreiben",
             "<b>Raspberry Pi Imager</b> öffnen → Modell wählen → Betriebssystem: "
             "<b>Eigenes Image verwenden</b> → die <b>.img.xz</b> wählen → Speicher → <b>Schreiben</b>. "
             "Keine Anpassungen nötig."),
            ("Anschliessen und einschalten",
             "Karte in den Pi, das UMC404HD wie rechts gezeigt verkabeln und sein USB-Kabel in den Pi stecken. "
             "Dann den Pi mit Strom versorgen. Der erste Start dauert 1–2 Minuten."),
            ("WLAN",
             "<b>Mit Netzwerkkabel</b> ist nichts zu tun.<br>"
             "<b>Ohne Kabel</b> erscheint nach etwa 1,5 Minuten das WLAN <b>AUDIOMIX-Setup</b>. Mit dem Handy "
             "verbinden, die Einrichtungsseite öffnet sich (sonst <b>http://10.42.0.1</b>): eigenes WLAN, "
             "Passwort, <b>Connect</b>."),
            ("Mixer öffnen",
             "Im Browser (PC, Tablet oder Handy im selben Netz):"
             "<span class='url'>http://audiomix.local:8080</span>"
             "Eingangsregler am UMC404HD so stellen, dass die Spitzen unter <b>INPUTS</b> bei etwa "
             "<b>−18 dBFS</b> liegen. Unter <b>SETUP</b> jedem Kanal Namen und Farbe geben."),
            ("Mischen – und immer aktuell",
             "Pro Kanal: Fader, Pan, Mute/Solo, Voreinstellungen <b>SSB / CW / DIGI</b>, Notch (Doppelklick auf "
             "einen Pfeifton im Spektrum) und AGC. Neue Version: <b>SYSTEM → CHECK → UPDATE NOW</b>. "
             "Stumm beim Senden: im SHACK-SERVER unter <b>Settings → Audio mixer</b>."),
        ],
        "help_title": "Wenn etwas nicht klappt",
        "help": [
            ("audiomix.local geht nicht (oft bei Android)",
             "IP von „audiomix“ im Router suchen: <b>http://&lt;IP&gt;:8080</b>."),
            ("Setup-WLAN kommt wieder",
             "Passwort falsch oder Netz zu weit weg – nochmals verbinden."),
            ("NO AUDIO oben rechts",
             "USB-Kabel zum UMC404HD prüfen. Unterspannung unter <b>SYSTEM → POWER SUPPLY</b>: "
             "Netzteil zu schwach."),
            ("Brummen oder Knistern",
             "Jedes Funkgerät über einen eigenen Übertrager, Ferrite auf die Kabel."),
            ("Vor dem Ausstecken",
             "Immer zuerst <b>SYSTEM → SHUT DOWN</b>, bis die grüne LED nicht mehr blinkt."),
            ("Service-Zugang (SSH)",
             "Datei <b>audiomix-access.txt</b> mit <i>user=admin</i> und <i>password=…</i> auf die Partition "
             "<b>bootfs</b> – wird beim Start gelesen und gelöscht."),
        ],
        "more": "Mehr:",
    },
}

CSS = """
@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html { font-family: "Inter", "Helvetica Neue", Arial, sans-serif; color: #1c2a2e;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin: 0; width: 210mm; height: 297mm; position: relative; overflow: hidden; }
.head { background: #03090b; color: #e6f6f6; padding: 10mm 14mm 7mm; display: flex; align-items: center; gap: 7mm; }
.head .logo { width: 23mm; height: 23mm; flex: none; }
.head .logo svg { width: 100%; height: 100%; }
.head .brand { font-size: 9pt; letter-spacing: 3px; color: #1fe0d0; font-weight: 700; }
.head .fam { font-size: 7.5pt; letter-spacing: 3px; color: #5f8d94; font-weight: 700; margin-bottom: 1mm; }
.head h1 { margin: 1mm 0 1.5mm; font-size: 25pt; color: #fff; letter-spacing: -0.3px; }
.head p { margin: 0; font-size: 11pt; color: #9db8bc; }
.main { padding: 7mm 14mm 0; display: grid; grid-template-columns: 1fr 60mm; gap: 8mm; }
.steps { display: grid; gap: 3.2mm; align-content: start; }
.step { display: grid; grid-template-columns: 10mm 1fr; gap: 4mm; }
.num { width: 10mm; height: 10mm; border-radius: 50%; background: #10958a; color: #fff;
       font-weight: 800; font-size: 13pt; display: flex; align-items: center; justify-content: center; }
.step h2 { margin: 0.8mm 0 1mm; font-size: 12pt; color: #0b6d65; }
.step p { margin: 0; font-size: 9pt; line-height: 1.45; }
.url { display: block; margin: 1.6mm 0; padding: 1.8mm 3.5mm; border-radius: 2mm; background: #03090b;
       color: #1fe0d0; font-weight: 700; font-size: 12pt; letter-spacing: .2px; }
.side { display: grid; gap: 4mm; align-content: start; }
.box { background: #eef6f6; border: 1px solid #cfe1e2; border-radius: 3mm; padding: 4mm 4.5mm; }
.box h3 { margin: 0 0 2.5mm; font-size: 10.5pt; color: #0b6d65; text-transform: uppercase; letter-spacing: 1px; }
.box ul { margin: 0; padding-left: 4mm; font-size: 8.6pt; line-height: 1.45; }
.box li { margin-bottom: 1.2mm; }
.wire svg { display: block; width: 100%; height: auto; margin: 0 0 2.5mm; }
.wire table { width: 100%; border-collapse: collapse; font-size: 8.2pt; margin-bottom: 1.8mm; }
.wire td { padding: .45mm 1mm; border-bottom: 1px solid rgba(0,0,0,.08); vertical-align: top; }
.wire td:first-child { font-weight: 800; width: 15mm; white-space: nowrap; }
.wire p { margin: 0; font-size: 7.8pt; line-height: 1.4; color: #34474b; }
.help { margin: 4mm 14mm 0; border-top: 2px solid #10958a; padding-top: 4mm; }
.help h3 { margin: 0 0 3mm; font-size: 11pt; color: #0b6d65; }
.help-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 2.5mm 8mm; font-size: 8.3pt; line-height: 1.4; }
.help-grid b.t { display: block; color: #1c2a2e; margin-bottom: .5mm; }
.foot { position: absolute; left: 14mm; right: 14mm; bottom: 8mm; display: flex; justify-content: space-between;
        font-size: 8pt; color: #5b6f73; border-top: 1px solid #cfe1e2; padding-top: 3mm; }
.foot .link { color: #10958a; font-weight: 600; }
"""

# Kanalfarben wie in der Oberfläche (Lime, Orange, Pink, Petrol)
CH_COLOURS = ("#7fd11b", "#ff9a1f", "#ff3ea5", "#12a89c")


def wire_box(t: dict) -> str:
    """Schema: 4 Funkgeräte -> Übertrager -> UMC404HD -> Pi, Ausgänge zu Lautsprecher/Kopfhörer"""

    radios, trafos, spk, phones = (html.escape(x) for x in t["wire_labels"])
    parts = []
    for i in range(4):
        y = 22 + i * 13
        c = CH_COLOURS[i]
        parts.append(
            f"<rect x='2' y='{y - 5}' width='16' height='10' rx='2' fill='{c}'/>"
            f"<text x='10' y='{y + 2.8}' font-size='7' font-weight='800' text-anchor='middle' fill='#fff'>{i + 1}</text>"
            f"<line x1='18' y1='{y}' x2='30' y2='{y}' stroke='{c}' stroke-width='1.6'/>"
            # Übertrager: zwei Spulen
            f"<circle cx='34' cy='{y}' r='3.6' fill='none' stroke='#34474b' stroke-width='1.1'/>"
            f"<circle cx='40' cy='{y}' r='3.6' fill='none' stroke='#34474b' stroke-width='1.1'/>"
            f"<line x1='44' y1='{y}' x2='60' y2='{y}' stroke='{c}' stroke-width='1.6'/>"
            f"<text x='64' y='{y + 2.4}' font-size='6.5' font-weight='700' fill='#cfe1e2'>IN {i + 1}</text>")
    svg = (
        "<svg viewBox='0 0 184 76' xmlns='http://www.w3.org/2000/svg' font-family='Inter, Arial, sans-serif'>"
        "<rect x='58' y='3' width='48' height='68' rx='3' fill='#03090b'/>"
        "<text x='82' y='11.5' font-size='6.3' font-weight='800' fill='#1fe0d0' text-anchor='middle'>UMC404HD</text>"
        + "".join(parts) +
        # Ausgänge
        "<line x1='106' y1='22' x2='118' y2='22' stroke='#10958a' stroke-width='1.6'/>"
        "<text x='120' y='24.5' font-size='6.5' fill='#1c2a2e'><tspan font-weight='800'>1/2</tspan> " + spk + "</text>"
        "<line x1='106' y1='35' x2='118' y2='35' stroke='#10958a' stroke-width='1.6'/>"
        "<text x='120' y='37.5' font-size='6.5' fill='#1c2a2e'><tspan font-weight='800'>3/4</tspan> " + phones + "</text>"
        # USB zum Pi
        "<text x='116' y='54' font-size='5.5' fill='#5b6f73' text-anchor='middle'>USB</text>"
        "<line x1='106' y1='58' x2='126' y2='58' stroke='#34474b' stroke-width='1.6' stroke-dasharray='3 2'/>"
        "<rect x='126' y='50' width='40' height='16' rx='2.5' fill='#0b6d65'/>"
        "<text x='146' y='60.5' font-size='6.5' font-weight='800' fill='#fff' text-anchor='middle'>Pi 4</text>"
        f"<text x='10' y='75' font-size='5.5' fill='#5b6f73' text-anchor='middle'>{radios}</text>"
        "</svg>")
    rows = "".join(f"<tr><td>{html.escape(a)}</td><td>{html.escape(b)}</td></tr>" for a, b in t["wire_rows"])
    return (f"<div class='box wire'><h3>{html.escape(t['wire_title'])}</h3>{svg}"
            f"<table>{rows}</table><p>{t['wire_note']}</p></div>")


def page_html(lang: str, logo: str, version: str) -> str:

    t = TEXT[lang]

    steps = "".join(
        f"<div class='step'><div class='num'>{i}</div><div><h2>{html.escape(title)}</h2><p>{body}</p></div></div>"
        for i, (title, body) in enumerate(t["steps"], 1))
    need = "".join(f"<li>{item}</li>" for item in t["need"])
    help_items = "".join(f"<div><b class='t'>{html.escape(title)}</b>{body}</div>" for title, body in t["help"])

    return f"""<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><style>{CSS}</style></head><body>
<div class="head">
  <div class="logo">{logo}</div>
  <div><div class="fam">SHACK-SERVER</div><div class="brand">{PRODUCT}</div><h1>{html.escape(t['title'])}</h1><p>{html.escape(t['subtitle'])}</p></div>
</div>
<div class="main">
  <div class="steps">{steps}</div>
  <div class="side"><div class="box"><h3>{html.escape(t['need_title'])}</h3><ul>{need}</ul></div>{wire_box(t)}</div>
</div>
<div class="help"><h3>{html.escape(t['help_title'])}</h3><div class="help-grid">{help_items}</div></div>
<div class="foot">
  <span>{html.escape(t['more'])} <span class="link">{URL}</span></span>
  <span>{PRODUCT}{(' · ' + html.escape(version)) if version else ''}</span>
</div>
</body></html>"""


def version() -> str:
    """Stand des Repos (Datum des letzten Commits), es gibt keine Versionsdatei"""
    try:
        return subprocess.run(["git", "-C", str(REPO), "log", "-1", "--format=%cs"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ""


def main() -> None:
    from playwright.sync_api import sync_playwright

    logo = (REPO / "web" / "assets" / "shack-server-logo.svg").read_text()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for lang, t in TEXT.items():
                page = browser.new_page()
                page.set_content(page_html(lang, logo, version()), wait_until="load")
                page.pdf(path=str(HERE / t["file"]), format="A4", print_background=True,
                         margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
                page.close()
                print(f"{lang}: {HERE / t['file']}")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
