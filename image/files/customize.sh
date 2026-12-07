#!/bin/bash
# ============================================================
# Läuft IM Raspberry-Pi-OS-Dateisystem (chroot) als root.
# Wird von build.sh aufgerufen - nicht auf einem echten Pi ausführen.
#
# Installiert, was deploy/install.sh installiert, plus WLAN-Hotspot,
# Service-Zugang und Hostname. Abgeleitet vom SHACK-SERVER-Image.
# ============================================================

set -Eeuo pipefail
trap 'echo "FEHLER in customize.sh Zeile $LINENO: $BASH_COMMAND" >&2' ERR

IMAGE_VERSION="${IMAGE_VERSION:-dev}"
APP_COMMIT="${APP_COMMIT:-unknown}"
HOSTNAME_NEW="${IMAGE_HOSTNAME:-audiomix}"
FILES=/tmp/audiomix-image
APP=/opt/audiomix
APP_USER=audiomix
LIB=/usr/local/lib/audiomix

export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

step() { echo; echo "== $* =="; }


step "Basis-Image"
. /etc/os-release
echo "$PRETTY_NAME, $(uname -m)"
[ "$(dpkg --print-architecture)" = arm64 ] || { echo "kein arm64-Image"; exit 1; }

KEEP=/tmp/audiomix-keep
mkdir -p "$KEEP"
cp -a /etc/machine-id "$KEEP/" 2>/dev/null || true
ssh_keys_before="$(ls /etc/ssh/ssh_host_* 2>/dev/null || true)"

# im chroot dürfen keine Dienste starten
printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
chmod 755 /usr/sbin/policy-rc.d


step "Systempakete"
apt-get update
apt-get install -y --no-install-recommends \
    python3 python3-numpy python3-scipy python3-cffi python3-venv python3-pip \
    libportaudio2 alsa-utils avahi-daemon curl ca-certificates iw rfkill


step "Dienstbenutzer $APP_USER"
if ! id "$APP_USER" >/dev/null 2>&1; then
    useradd --system --home /var/lib/audiomix --shell /usr/sbin/nologin \
        --comment "SHACK AUDIO MIXER" "$APP_USER"
fi
usermod -aG audio "$APP_USER"
install -d -o "$APP_USER" -g "$APP_USER" /var/lib/audiomix
id "$APP_USER"


step "Audio-Mixer nach $APP"
rm -rf "$APP"
install -d "$APP"
cp -r "$FILES/app/backend" "$FILES/app/web" "$APP/"
python3 -m venv --system-site-packages "$APP/venv"
"$APP/venv/bin/pip" install --no-cache-dir --disable-pip-version-check sounddevice
"$APP/venv/bin/python" -c "import numpy, scipy, sounddevice; print('numpy', numpy.__version__, 'scipy', scipy.__version__, 'sounddevice', sounddevice.__version__)"
install -m 644 "$FILES/app/deploy/audiomix.service" /etc/systemd/system/audiomix.service
install -m 644 "$FILES/app/deploy/audiomix.default" /etc/default/audiomix
ln -sf /etc/systemd/system/audiomix.service /etc/systemd/system/multi-user.target.wants/audiomix.service


step "Tests + Probelauf"
(cd "$APP/backend" && "$APP/venv/bin/python" -m tests.test_mixer)
(cd "$APP/backend" && exec "$APP/venv/bin/python" -m audiomix --simulate --port 18080 \
    --state /tmp/audiomix-smoke.json --web "$APP/web") &
smoke=$!
ok=0
for _ in $(seq 1 40); do
    if curl -fsS --max-time 3 http://127.0.0.1:18080/ 2>/dev/null | grep -q "AUDIO MIX"; then
        ok=1
        break
    fi
    sleep 2
done
kill "$smoke" 2>/dev/null || true
wait "$smoke" 2>/dev/null || true
rm -f /tmp/audiomix-smoke.json
[ "$ok" = 1 ] || { echo "Audio-Mixer hat nicht geantwortet"; exit 1; }
echo "Audio-Mixer antwortet"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +


step "WLAN-Einrichtung (Hotspot)"
install -d "$LIB"
install -m 755 "$FILES/wifi-setup.py" "$LIB/wifi-setup.py"
python3 -m py_compile "$LIB/wifi-setup.py"
rm -rf "$LIB/__pycache__"
install -m 644 "$FILES/audiomix-wifi-setup.service" /etc/systemd/system/audiomix-wifi-setup.service
ln -sf /etc/systemd/system/audiomix-wifi-setup.service /etc/systemd/system/multi-user.target.wants/audiomix-wifi-setup.service
install -d /etc/NetworkManager/dnsmasq-shared.d
install -m 644 "$FILES/captive-portal.conf" /etc/NetworkManager/dnsmasq-shared.d/audiomix-captive-portal.conf
install -d /etc/NetworkManager/conf.d
install -m 644 "$FILES/wifi-powersave-off.conf" /etc/NetworkManager/conf.d/audiomix-wifi-powersave-off.conf


step "Service-Zugang (audiomix-access.txt auf bootfs)"
install -m 755 "$FILES/audiomix-access.sh" "$LIB/audiomix-access.sh"
install -m 644 "$FILES/audiomix-access.service" /etc/systemd/system/audiomix-access.service
ln -sf /etc/systemd/system/audiomix-access.service /etc/systemd/system/multi-user.target.wants/audiomix-access.service


step "Hostname $HOSTNAME_NEW"
echo "$HOSTNAME_NEW" >/etc/hostname
if grep -q '^127\.0\.1\.1' /etc/hosts; then
    sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t$HOSTNAME_NEW/" /etc/hosts
else
    printf '127.0.1.1\t%s\n' "$HOSTNAME_NEW" >>/etc/hosts
fi


step "Versionsinfo"
cat >/etc/audiomix-image <<EOF
AUDIOMIX_IMAGE_VERSION=$IMAGE_VERSION
AUDIOMIX_IMAGE_BUILT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
AUDIOMIX_IMAGE_BASE="$PRETTY_NAME"
AUDIOMIX_COMMIT=$APP_COMMIT
EOF
cat /etc/audiomix-image


step "Aufräumen"
rm -f /usr/sbin/policy-rc.d
apt-get clean
rm -rf /var/lib/apt/lists/* /root/.cache /var/tmp/*
find /var/log -type f -exec truncate -s 0 {} +
rm -f /root/.bash_history

if [ -z "$ssh_keys_before" ]; then
    rm -f /etc/ssh/ssh_host_*
fi
if [ -e "$KEEP/machine-id" ]; then
    cp -a "$KEEP/machine-id" /etc/machine-id
fi
rm -rf "$KEEP"

echo
echo "customize.sh fertig"
