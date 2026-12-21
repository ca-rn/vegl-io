#!/usr/bin/env bash
# Trasforma il Raspberry col monitor touch in uno schermo allarmi che mostra la pagina del server.
# Uso:   sudo bash deploy/install-kiosk.sh http://IP-DEL-SERVER:8080
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "Esegui con sudo"; exit 1; fi
URL="${1:-}"
if [[ -z "$URL" ]]; then echo "Uso: sudo bash $0 http://IP-DEL-SERVER:8080"; exit 1; fi
HERE="$(cd "$(dirname "$0")" && pwd)"   # cartella che contiene kiosk.sh
DESKTOP_USER="${SUDO_USER:-pi}"
DESKTOP_HOME="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"

echo "==> Pacchetti"
apt-get update
apt-get install -y curl
if ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null; then
  apt-get install -y chromium || apt-get install -y chromium-browser
fi

echo "==> Script kiosk"
mkdir -p /opt/siaip /etc/siaip
install -m 755 "$HERE/kiosk.sh" /opt/siaip/kiosk.sh
echo "SIAIP_URL=$URL" > /etc/siaip/kiosk.conf

echo "==> Avvio automatico per l'utente $DESKTOP_USER"
LINE="/opt/siaip/kiosk.sh &"
if command -v labwc >/dev/null; then
  F="$DESKTOP_HOME/.config/labwc/autostart"
  mkdir -p "$(dirname "$F")"; touch "$F"
  grep -qF "$LINE" "$F" || echo "$LINE" >> "$F"
elif [[ -f "$DESKTOP_HOME/.config/wayfire.ini" ]]; then
  F="$DESKTOP_HOME/.config/wayfire.ini"
  grep -q '^\[autostart\]' "$F" || printf '\n[autostart]\n' >> "$F"
  grep -q 'siaip_kiosk' "$F" || sed -i '/^\[autostart\]/a siaip_kiosk = /opt/siaip/kiosk.sh' "$F"
else
  F="$DESKTOP_HOME/.config/autostart/siaip-kiosk.desktop"
  mkdir -p "$(dirname "$F")"
  printf '[Desktop Entry]\nType=Application\nName=Allarmi SIA IP\nExec=/opt/siaip/kiosk.sh\n' > "$F"
fi
chown -R "$DESKTOP_USER": "$DESKTOP_HOME/.config"

# niente salvaschermo: il monitor deve restare acceso
command -v raspi-config >/dev/null && raspi-config nonint do_blanking 1 || true

echo
echo "Fatto. Il monitor mostrerà $URL al prossimo avvio (sudo reboot)."
echo "Se sul server hai impostato una password, aggiungi l'IP di questo Raspberry"
echo "($(hostname -I | awk '{print $1}')) in 'trusted' nel config.toml del server."
echo "Per cambiare indirizzo del server: sudo nano /etc/siaip/kiosk.conf"
