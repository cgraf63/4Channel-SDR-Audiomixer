#!/usr/bin/env bash
# ============================================================
# SHACK AUDIO MIXER - Installation auf Raspberry Pi OS (Lite empfohlen)
#
#   sudo ./deploy/install.sh                 im geklonten Repo: installiert nach
#                                            /opt/audiomix (Git-Kopie, damit das
#                                            Update aus der Oberfläche geht) und startet
#   sudo ./deploy/install.sh --image         beim Image-Bau im chroot: wie oben,
#                                            startet aber nichts
#   sudo /opt/audiomix/deploy/install.sh --system-files
#                                            nur Dienste, Update-Helfer und sudo-Regel
#                                            (ruft das Update selbst auf)
# ============================================================
set -Eeuo pipefail
trap 'echo "ERROR: install.sh Zeile $LINENO: $BASH_COMMAND" >&2' ERR

MODE="${1:-install}"
case "$MODE" in install|--image|--system-files) ;; *) echo "unbekannte Option: $MODE"; exit 2 ;; esac
[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo ausführen."; exit 1; }

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP=/opt/audiomix
APP_USER=audiomix
REMOTE="${AUDIOMIX_REMOTE:-https://github.com/cgraf63/4Channel-SDR-Audiomixer.git}"

step() { echo; echo "==> $*"; }


system_files() {
    step "Dienste, Update-Helfer, sudo-Regel"
    install -m 644 "$APP/deploy/audiomix.service" /etc/systemd/system/audiomix.service
    install -m 644 "$APP/deploy/audiomix-update.service" /etc/systemd/system/audiomix-update.service
    install -m 755 "$APP/deploy/audiomix-update" /usr/local/sbin/audiomix-update
    install -m 755 "$APP/deploy/audiomix-ssh" /usr/local/sbin/audiomix-ssh
    # Remote-Pult über USB braucht Zugriff auf serielle Ports (auch bei Updates nachziehen)
    if id "$APP_USER" >/dev/null 2>&1; then usermod -aG dialout "$APP_USER"; fi
    install -m 440 "$APP/deploy/sudoers-audiomix" /etc/sudoers.d/010_audiomix.new
    if visudo -cf /etc/sudoers.d/010_audiomix.new >/dev/null; then
        mv -f /etc/sudoers.d/010_audiomix.new /etc/sudoers.d/010_audiomix
    else
        rm -f /etc/sudoers.d/010_audiomix.new
        echo "ERROR: sudo-Regel ungültig - nicht installiert"
        return 1
    fi
    [ -f /etc/default/audiomix ] || install -m 644 "$APP/deploy/audiomix.default" /etc/default/audiomix
}

if [ "$MODE" = "--system-files" ]; then
    system_files
    exit 0
fi


step "Pakete"
apt-get update
apt-get install -y --no-install-recommends \
    python3 python3-numpy python3-scipy python3-cffi python3-venv python3-pip \
    libportaudio2 alsa-utils git ca-certificates curl avahi-daemon sudo

step "Benutzer $APP_USER (Gruppen audio, video)"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home /var/lib/audiomix --shell /usr/sbin/nologin \
    --comment "SHACK AUDIO MIXER" "$APP_USER"
usermod -aG audio,video,dialout "$APP_USER"   # dialout: Remote-Pult über USB
install -d -o "$APP_USER" -g "$APP_USER" /var/lib/audiomix

step "Code nach $APP (Git-Kopie)"
if [ "$SRC" != "$APP" ]; then
    tmp="$(mktemp -d)"
    if git -c safe.directory='*' -C "$SRC" rev-parse HEAD >/dev/null 2>&1; then
        git -c safe.directory='*' clone --quiet --depth 50 "file://$SRC" "$tmp/app"
        git -C "$tmp/app" checkout --quiet -B main
        git -C "$tmp/app" remote set-url origin "$REMOTE"
    else
        echo "Achtung: $SRC ist keine Git-Kopie - das Update aus der Oberfläche geht dann nicht."
        mkdir -p "$tmp/app"
        cp -a "$SRC/." "$tmp/app/"
    fi
    if [ -d "$APP/venv" ]; then
        mv "$APP/venv" "$tmp/app/venv"
    fi
    rm -rf "$APP"
    mv "$tmp/app" "$APP"
    rm -rf "$tmp"
fi
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
chown -R "$APP_USER:$APP_USER" "$APP"
git -c safe.directory='*' -C "$APP" log -1 --format='Version: %h vom %cs - %s' 2>/dev/null || true

step "Python-Umgebung"
[ -d "$APP/venv" ] || python3 -m venv --system-site-packages "$APP/venv"
"$APP/venv/bin/pip" install --quiet --no-cache-dir --disable-pip-version-check -r "$APP/backend/requirements.txt"
chown -R root:root "$APP/venv"
"$APP/venv/bin/python" -c "import numpy, scipy, sounddevice; print('numpy', numpy.__version__, '| scipy', scipy.__version__, '| sounddevice', sounddevice.__version__)"

step "Tests"
(cd "$APP/backend" && PYTHONDONTWRITEBYTECODE=1 "$APP/venv/bin/python" -m tests.test_mixer)

system_files

step "Dienst"
if [ "$MODE" = "--image" ]; then
    ln -sf /etc/systemd/system/audiomix.service /etc/systemd/system/multi-user.target.wants/audiomix.service
    echo "aktiviert (startet beim ersten Boot)"
else
    systemctl daemon-reload
    systemctl enable audiomix.service
    systemctl restart audiomix.service
    sleep 2
    systemctl --no-pager --lines=8 status audiomix.service || true
    IP="$(hostname -I | awk '{print $1}')"
    echo
    echo "Fertig. Oberfläche: http://$IP:8080/  bzw.  http://$(hostname).local:8080/"
    echo "Audiogeräte anzeigen:  cd $APP/backend && sudo -u $APP_USER ../venv/bin/python -m audiomix --list-devices"
    echo "Log ansehen:           journalctl -u audiomix -f"
fi
