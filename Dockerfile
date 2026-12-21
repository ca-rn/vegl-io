FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# segno: codice QR per attivare la doppia verifica (senza, si inserisce la chiave a mano)
RUN pip install --no-cache-dir "aiohttp>=3.9,<4" "cryptography>=42" "segno>=1.6" tzdata

WORKDIR /app
COPY siaip ./siaip
COPY tools ./tools
COPY tests ./tests

# 10001 = ricevitore SIA DC-09 (TCP e UDP), 8080 = pagina web,
# 25/587/465 = allarmi e foto via email (solo con [smtp] enabled = true)
EXPOSE 10001/tcp 10001/udp 8080/tcp 25/tcp 587/tcp 465/tcp
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"

# la centrale (pagina, archivio, notifiche); il ricevitore SIA separato usa la stessa immagine:
#   python -m siaip.receiver   (vedi docker-compose.yml, servizio veglio-rx)
CMD ["python", "-m", "siaip.server", "-c", "/config/config.toml"]
