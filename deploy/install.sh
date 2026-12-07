#!/usr/bin/env bash
# Installation auf Raspberry Pi OS (Bookworm/Trixie, empfohlen: Lite ohne Desktop).
# Aufruf im Repo-Ordner:  sudo ./deploy/install.sh
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo ausführen."; exit 1; }
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/opt/audiomix

echo "==> Pakete"
apt-get update
apt-get install -y python3 python3-venv python3-pip python3-numpy python3-scipy libportaudio2

echo "==> Benutzer audiomix (Gruppe audio)"
id audiomix >/dev/null 2>&1 || useradd --system --home /var/lib/audiomix --shell /usr/sbin/nologin -G audio audiomix

echo "==> Dateien nach $DEST"
mkdir -p "$DEST"
rm -rf "$DEST/backend" "$DEST/web"
cp -r "$REPO/backend" "$REPO/web" "$DEST/"

echo "==> Python-Umgebung"
[ -d "$DEST/venv" ] || python3 -m venv --system-site-packages "$DEST/venv"
"$DEST/venv/bin/pip" install --quiet --upgrade sounddevice

echo "==> Einstellungen /etc/default/audiomix"
if [ ! -f /etc/default/audiomix ]; then
  cp "$REPO/deploy/audiomix.default" /etc/default/audiomix
fi

echo "==> Dienst"
cp "$REPO/deploy/audiomix.service" /etc/systemd/system/audiomix.service
systemctl daemon-reload
systemctl enable --now audiomix
sleep 2
systemctl --no-pager --lines=8 status audiomix || true

IP=$(hostname -I | awk '{print $1}')
echo
echo "Fertig. Oberfläche: http://$IP:8080/  bzw.  http://$(hostname).local:8080/"
echo "Audiogeräte anzeigen:  cd $DEST/backend && sudo -u audiomix ../venv/bin/python -m audiomix --list-devices"
echo "Log ansehen:           journalctl -u audiomix -f"
