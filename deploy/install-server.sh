#!/usr/bin/env bash
# Installa il ricevitore su Ubuntu Server 22.04 / 24.04 (va bene anche Debian o Raspberry Pi OS).
# Uso, dalla cartella del progetto:   sudo bash deploy/install-server.sh
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "Esegui con sudo"; exit 1; fi
SRC="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> Pacchetti"
apt-get update
apt-get install -y python3 python3-aiohttp python3-cryptography
# Ubuntu 22.04 ha Python 3.10: serve tomli per leggere la configurazione
python3 -c 'import tomllib' 2>/dev/null || apt-get install -y python3-tomli

echo "==> Programma in /opt/siaip"
id siaip >/dev/null 2>&1 || useradd --system --home /var/lib/siaip --shell /usr/sbin/nologin siaip
mkdir -p /opt/siaip /etc/siaip /var/lib/siaip
rm -rf /opt/siaip/siaip
cp -r "$SRC/siaip" "$SRC/deploy" "$SRC/tools" "$SRC/tests" /opt/siaip/
# i file copiati da Windows con scp possono arrivare leggibili solo dal proprietario
chown -R root:root /opt/siaip
chmod -R u=rwX,go=rX /opt/siaip
chown -R siaip:siaip /var/lib/siaip

if [[ ! -f /etc/siaip/config.toml ]]; then
  sed 's#^db = .*#db = "/var/lib/siaip/siaip.db"#' "$SRC/config.example.toml" > /etc/siaip/config.toml
  echo "    creato /etc/siaip/config.toml: modificalo con i tuoi account"
fi
# installazione senza Docker: un solo servizio, con il ricevitore SIA dentro la centrale
if grep -q '^mode *=' /etc/siaip/config.toml; then
  sed -i '/^\[receiver\]/,/^\[/ s|^mode *=.*|mode = "integrato"|' /etc/siaip/config.toml
else
  sed -i '/^\[receiver\]/a mode = "integrato"' /etc/siaip/config.toml
fi
chown root:siaip /etc/siaip/config.toml
chmod 640 /etc/siaip/config.toml   # contiene le chiavi AES

echo "==> Servizio systemd"
cp "$SRC/deploy/siaip.service" /etc/systemd/system/siaip.service
systemctl daemon-reload
systemctl enable siaip.service
systemctl restart siaip.service

# porte nel firewall, solo se ufw è attivo
RX_PORT=$(sed -n '/^\[receiver\]/,/^\[/s/^port *= *\([0-9]*\).*/\1/p' /etc/siaip/config.toml | head -1)
WEB_PORT=$(sed -n '/^\[web\]/,/^\[/s/^port *= *\([0-9]*\).*/\1/p' /etc/siaip/config.toml | head -1)
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  echo "==> Firewall ufw: apro ${RX_PORT:-10001} tcp/udp e ${WEB_PORT:-8080} tcp"
  ufw allow "${RX_PORT:-10001}/tcp" comment "SIA DC-09"
  ufw allow "${RX_PORT:-10001}/udp" comment "SIA DC-09"
  ufw allow "${WEB_PORT:-8080}/tcp" comment "Allarmi web"
fi

sleep 2
systemctl --no-pager --lines=5 status siaip.service || true

IP=$(hostname -I | awk '{print $1}')
echo
echo "Fatto."
echo "  - Configurazione: sudo nano /etc/siaip/config.toml  poi  sudo systemctl restart siaip"
echo "  - Centrale:       ricevitore IP $IP porta ${RX_PORT:-10001} (SIA DC-09)"
echo "  - Pagina web:     http://$IP:${WEB_PORT:-8080}"
echo "  - Log:            journalctl -u siaip -f"
echo "  - Prova:          cd /opt/siaip && python3 tools/simula_centrale.py"
