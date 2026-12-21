#!/usr/bin/env bash
# Apre la pagina allarmi a schermo intero sul monitor touch e la riapre se si chiude.
# L'indirizzo del server è in /etc/siaip/kiosk.conf (SIAIP_URL=http://...:8080).
[[ -f /etc/siaip/kiosk.conf ]] && . /etc/siaip/kiosk.conf
URL="${SIAIP_URL:-http://localhost:8080}"
BROWSER=$(command -v chromium || command -v chromium-browser)

# aspetta che il servizio risponda
for _ in $(seq 1 60); do curl -fs "$URL" >/dev/null && break; sleep 1; done

# --password-store=basic: senza, dopo un riavvio Chromium aspetta lo sblocco del portachiavi di sistema
# (la richiesta resta nascosta dietro la finestra a schermo intero) e lo schermo rimane bianco.
while true; do
  "$BROWSER" --kiosk --noerrdialogs --disable-infobars --no-first-run \
    --password-store=basic --lang=it \
    --disable-session-crashed-bubble --disable-features=Translate,TranslateUI \
    --autoplay-policy=no-user-gesture-required \
    --overscroll-history-navigation=0 --disable-pinch \
    --check-for-update-interval=31536000 \
    --user-data-dir="$HOME/.config/siaip-kiosk" \
    "$URL"
  sleep 2
done
