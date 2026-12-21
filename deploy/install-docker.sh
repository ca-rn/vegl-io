#!/usr/bin/env bash
# Alarmio: avvio come container Docker.
# Uso, dalla cartella del progetto sul server:
#   sudo bash deploy/install-docker.sh [--trusted IP[,IP]] [--domain NOME] [--no-https]
#   --trusted IP    IP che vedono la pagina senza login (es. il Raspberry col monitor)
#   --domain NOME   attiva l'HTTPS per l'accesso da remoto (es. allarmi.duckdns.org); il dominio deve
#                   puntare all'IP pubblico e il router deve inoltrare le porte 80 e 443 a questo server
#   --no-https      spegne l'HTTPS
# Rilanciarlo dopo aver copiato una versione nuova ricostruisce l'immagine; config e database restano.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "Esegui con sudo"; exit 1; fi
TRUSTED=""; DOMAIN=""; NOHTTPS=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --trusted) TRUSTED="${2:-}"; shift 2 ;;
    --domain)  DOMAIN="${2:-}"; shift 2 ;;
    --no-https) NOHTTPS=1; shift ;;
    *) echo "Opzione sconosciuta: $1"; exit 1 ;;
  esac
done
cd "$(dirname "$0")/.."
docker compose version >/dev/null || { echo "Serve Docker con il plugin compose"; exit 1; }
mkdir -p config data

# --- passaggio dalla vecchia installazione systemd (se c'è): si tengono config e database
if [[ -f /etc/systemd/system/siaip.service ]]; then
  echo "==> Rimuovo il vecchio servizio systemd siaip"
  systemctl disable --now siaip.service || true
  rm -f /etc/systemd/system/siaip.service
  systemctl daemon-reload
  [[ -f config/config.toml || ! -f /etc/siaip/config.toml ]] || cp /etc/siaip/config.toml config/config.toml
  [[ -f data/siaip.db || ! -f /var/lib/siaip/siaip.db ]] || cp /var/lib/siaip/siaip.db data/siaip.db
  rm -rf /opt/siaip /etc/siaip /var/lib/siaip
  id siaip >/dev/null 2>&1 && userdel siaip || true
fi

if [[ ! -f config/config.toml ]]; then
  cp config.example.toml config/config.toml
  echo "    creato config/config.toml"
fi
# nel container il database sta nel volume /data
sed -i 's#^db = .*#db = "/data/siaip.db"#' config/config.toml
sed -i '/^password *= */d' config/config.toml
if [[ -n "$TRUSTED" ]]; then
  if ! [[ "$TRUSTED" =~ ^[0-9a-fA-F.:/,]+$ ]]; then echo "IP non valido: $TRUSTED"; exit 1; fi
  LIST="[\"${TRUSTED//,/\", \"}\"]"
  if grep -q '^trusted *=' config/config.toml; then
    sed -i "s#^trusted *=.*#trusted = $LIST#" config/config.toml
  else
    sed -i "/^\[web\]/a trusted = $LIST" config/config.toml
  fi
  echo "    accesso senza login per: $LIST"
fi
chmod 640 config/config.toml   # contiene le chiavi AES
chmod -R u=rwX,go=rX siaip tools tests deploy

WEB_PORT=$(sed -n '/^\[web\]/,/^\[/s/^port *= *\([0-9]*\).*/\1/p' config/config.toml | head -1)
RX_PORT=$(sed -n '/^\[receiver\]/,/^\[/s/^port *= *\([0-9]*\).*/\1/p' config/config.toml | head -1)
WEB_PORT=${WEB_PORT:-8080}; RX_PORT=${RX_PORT:-10001}

# --- HTTPS (file .env letto da docker compose)
touch .env
if [[ -n "$DOMAIN" ]]; then
  if ! [[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then echo "Dominio non valido: $DOMAIN"; exit 1; fi
  printf 'COMPOSE_PROFILES=https\nDOMAIN=%s\nWEB_PORT=%s\n' "$DOMAIN" "$WEB_PORT" > .env
  echo "    HTTPS attivo per https://$DOMAIN"
elif [[ $NOHTTPS -eq 1 ]]; then
  docker compose --profile https stop caddy 2>/dev/null || true
  docker compose --profile https rm -f caddy 2>/dev/null || true
  : > .env
  echo "    HTTPS spento"
fi
DOMAIN=$(sed -n 's/^DOMAIN=//p' .env)

echo "==> Costruisco e avvio Alarmio"
docker compose up -d --build --remove-orphans

if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  echo "==> Firewall ufw"
  ufw allow "${RX_PORT}/tcp" comment "Alarmio SIA DC-09"
  ufw allow "${RX_PORT}/udp" comment "Alarmio SIA DC-09"
  ufw allow "${WEB_PORT}/tcp" comment "Alarmio web (rete locale)"
  if [[ -n "$DOMAIN" ]]; then
    ufw allow 80/tcp comment "Alarmio certificato HTTPS"
    ufw allow 443/tcp comment "Alarmio HTTPS"
  fi
fi

sleep 4
docker compose ps
docker compose logs --tail 8 siaip

IP=$(hostname -I | awk '{print $1}')
echo
echo "Fatto: Alarmio"
echo "  - Centrali in rete locale: ricevitore $IP porta $RX_PORT (TCP/UDP, SIA DC-09)"
echo "  - Centrali da internet:    IP pubblico (o dominio) porta $RX_PORT, inoltrata dal router a $IP"
echo "  - Pagina in rete locale:   http://$IP:$WEB_PORT"
[[ -n "$DOMAIN" ]] && echo "  - Pagina da remoto:        https://$DOMAIN   (router: 80 e 443 -> $IP)"
echo "  - Log:                     sudo docker compose logs -f"
echo "  - Utenti:                  sudo docker exec -it siaip python -m siaip.admin add NOME --role admin"
