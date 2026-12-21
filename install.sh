#!/usr/bin/env bash
# Alarmio — installazione veloce su un server Linux (Ubuntu, Debian, ecc.) con Docker.
# Copyright (c) 2026 CA-RN.COM - Tutti i diritti riservati. Vedi LICENSE.
#
#   curl -fsSL https://raw.githubusercontent.com/ALARMIO_OWNER/alarmio/main/install.sh | sudo bash
#
# Con HTTPS e ricezione email (il dominio deve già puntare all'IP del server):
#   curl -fsSL https://raw.githubusercontent.com/ALARMIO_OWNER/alarmio/main/install.sh | sudo bash -s -- --domain allarmi.tuodominio.it --email
#
# Opzioni:
#   --domain NOME   pagina in HTTPS con certificato Let's Encrypt automatico (porte 80 e 443)
#   --email         riceve allarmi e foto via email da telecamere e NVR (porte 587 e 465)
#   --dir CARTELLA  dove installare (predefinita /opt/alarmio)
#   --branch NOME   ramo da installare (predefinito main)
# Rilanciato su un'installazione esistente la aggiorna: configurazione e dati restano.
set -euo pipefail

REPO="${ALARMIO_REPO:-https://github.com/ALARMIO_OWNER/alarmio.git}"
BRANCH="main"; DIR="/opt/alarmio"; DOMAIN=""; EMAIL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --email)  EMAIL=1; shift ;;
    --dir)    DIR="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "Opzione sconosciuta: $1"; exit 1 ;;
  esac
done

say()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mErrore: %s\033[0m\n' "$*"; exit 1; }

[[ $EUID -eq 0 ]] || fail "lancia lo script con sudo"
if [[ -n "$DOMAIN" && ! "$DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then fail "dominio non valido: $DOMAIN"; fi

# ------------------------------------------------------------------ programmi necessari
say "Controllo i programmi necessari"
if ! command -v git >/dev/null || ! command -v curl >/dev/null; then
  if command -v apt-get >/dev/null; then apt-get update -qq && apt-get install -y -qq git curl ca-certificates
  elif command -v dnf >/dev/null; then dnf install -y -q git curl
  else fail "installa git e curl, poi rilancia"; fi
fi
if ! command -v docker >/dev/null; then
  say "Installo Docker (script ufficiale get.docker.com)"
  curl -fsSL https://get.docker.com | sh
fi
docker compose version >/dev/null 2>&1 || fail "manca il plugin 'docker compose'"
systemctl enable --now docker >/dev/null 2>&1 || true

# ------------------------------------------------------------------ codice
if [[ -d "$DIR/.git" ]]; then
  say "Aggiorno Alarmio in $DIR"
  git -C "$DIR" fetch --depth 1 origin "$BRANCH"
  git -C "$DIR" reset --hard "origin/$BRANCH"
else
  say "Scarico Alarmio in $DIR"
  git clone --depth 1 --branch "$BRANCH" "$REPO" "$DIR"
fi
cd "$DIR"
mkdir -p config data

# ------------------------------------------------------------------ configurazione (solo la prima volta)
CFG=config/config.toml
if [[ ! -f $CFG ]]; then
  say "Creo la configurazione"
  cp config.example.toml "$CFG"
  KEY=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
  sed -i "s|^# monitor_key = .*|monitor_key = \"$KEY\"|" "$CFG"
  echo "    chiave del sinottico senza login creata (la trovi in $DIR/$CFG)"
fi
sed -i 's|^db = .*|db = "/data/siaip.db"|' "$CFG"      # nel container il database sta nel volume /data

if [[ -n "$DOMAIN" ]]; then
  # con HTTPS la pagina passa da Caddy: il server web ascolta solo in locale
  sed -i '/^\[web\]/,/^\[/ s|^host = .*|host = "127.0.0.1"|' "$CFG"
  WEB_PORT=$(sed -n '/^\[web\]/,/^\[/ s/^port *= *\([0-9]*\).*/\1/p' "$CFG" | head -1)
  printf 'COMPOSE_PROFILES=https\nDOMAIN=%s\nWEB_PORT=%s\n' "$DOMAIN" "${WEB_PORT:-8080}" > .env
fi
touch .env

if [[ $EMAIL -eq 1 ]]; then
  sed -i '/^\[smtp\]/,/^\[/ s|^enabled = .*|enabled = true|' "$CFG"
  sed -i '/^\[smtp\]/,/^\[/ s|^ports = .*|ports = [587]         # la 25 è bloccata da quasi tutti i provider|' "$CFG"
  [[ -n "$DOMAIN" ]] && sed -i "/^\[smtp\]/,/^\[/ s|^# hostname = .*|hostname = \"$DOMAIN\"|" "$CFG"
fi
chmod 600 "$CFG"
chmod 700 config data

# ------------------------------------------------------------------ avvio
say "Costruisco e avvio i container"
docker compose up -d --build --remove-orphans

WEB_PORT=$(sed -n '/^\[web\]/,/^\[/ s/^port *= *\([0-9]*\).*/\1/p' "$CFG" | head -1); WEB_PORT=${WEB_PORT:-8080}
RX_PORT=$(sed -n '/^\[receiver\]/,/^\[/ s/^port *= *\([0-9]*\).*/\1/p' "$CFG" | head -1); RX_PORT=${RX_PORT:-10001}
for _ in $(seq 1 30); do
  curl -fs "http://127.0.0.1:$WEB_PORT/healthz" >/dev/null 2>&1 && break
  sleep 1
done
curl -fs "http://127.0.0.1:$WEB_PORT/healthz" >/dev/null 2>&1 || fail "Alarmio non risponde: guarda 'docker compose logs siaip'"

# primo amministratore, con password casuale mostrata una sola volta
ADMIN_MSG=""
if [[ -z "$(docker exec siaip python -m siaip.admin list 2>/dev/null)" ]]; then
  say "Creo il primo amministratore"
  ADMIN_MSG=$(docker exec siaip python -m siaip.admin add admin --role admin --name Amministratore --random-password)
fi

# ------------------------------------------------------------------ firewall
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  say "Apro le porte nel firewall (ufw)"
  ufw allow "$RX_PORT/tcp" comment "Alarmio SIA DC-09" >/dev/null
  ufw allow "$RX_PORT/udp" comment "Alarmio SIA DC-09" >/dev/null
  if [[ -n "$DOMAIN" ]]; then
    ufw allow 80/tcp comment "Alarmio certificato" >/dev/null
    ufw allow 443/tcp comment "Alarmio HTTPS" >/dev/null
  else
    ufw allow "$WEB_PORT/tcp" comment "Alarmio web" >/dev/null
  fi
  if [[ $EMAIL -eq 1 ]]; then
    ufw allow 587/tcp comment "Alarmio email" >/dev/null
    ufw allow 465/tcp comment "Alarmio email TLS" >/dev/null
  fi
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "================================================================"
echo " Alarmio è in funzione"
echo "================================================================"
if [[ -n "$DOMAIN" ]]; then echo " Pagina:        https://$DOMAIN"; else echo " Pagina:        http://$IP:$WEB_PORT"; fi
echo " Centrali:      ${DOMAIN:-$IP} porta $RX_PORT (TCP/UDP, SIA DC-09)"
[[ $EMAIL -eq 1 ]] && echo " Email/foto:    ${DOMAIN:-$IP} porta 587 (STARTTLS) o 465 (SSL/TLS)"
if [[ -n "$ADMIN_MSG" ]]; then
  echo
  echo " Primo accesso: utente admin"
  echo " $(echo "$ADMIN_MSG" | grep '^Password:')"
fi
echo
echo " Se il server ha un firewall del provider (pannello cloud), apri lì le stesse porte."
echo " Aggiornare:    rilancia questo script"
echo " Log:           cd $DIR && sudo docker compose logs -f"
echo " Utenti:        sudo docker exec -it siaip python -m siaip.admin passwd admin"
echo "================================================================"
