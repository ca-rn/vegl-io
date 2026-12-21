# Alarmio

**Centrale di ricezione allarmi e centrale operativa web**, per istituti di vigilanza, installatori e
centrali private. Riceve gli eventi dalle centrali d'allarme in **SIA DC-09 (SIA IP)** e dalle
**telecamere / NVR via email con le foto**, e li fa gestire agli operatori da browser, telefono e PC.

Copyright © 2026 [CA-RN.COM](https://ca-rn.com) — **tutti i diritti riservati**.
Il codice è pubblicato per consultazione: per usarlo nella vostra centrale serve una licenza
di CA-RN.COM (contatti su [ca-rn.com](https://ca-rn.com)). Vedi [LICENSE](LICENSE).

```
 Centrali d'allarme ──TCP/UDP 10001 (SIA DC-09, AES)──┐
 Telecamere / NVR ────SMTP 587/465 (email + foto)─────┼──►  Alarmio (Docker) ──► SQLite
                                                       │          │
                                         HTTPS 443 ◄───┘          ├──► operatori: browser, app Windows, iPhone/Android
                                                                  └──► monitor sinottico (Raspberry, TV in sala)
```

## Cosa fa

**Ricezione**
- SIA DC-09 su TCP e UDP: `SIA-DCS`, `ADM-CID` (Contact ID) e `NULL` (supervisione), CRC e lunghezza verificati,
  cifratura **AES-128/192/256** per impianto, duplicati scartati, NAK con il motivo nel log.
- **Email da qualsiasi marca** (Hikvision, Dahua, Uniview, Axis, centrali con modulo email…): ogni impianto ha il
  suo utente e password SMTP; l'email diventa un evento dell'impianto (movimento, linea, intrusione, manomissione,
  guasto, incendio, prova) e le **foto allegate** si vedono nella scheda dell'allarme.
- Supervisione per impianto, blocco automatico degli indirizzi che mandano dati non validi.

**Centrale operativa**
- Allarmi in ordine di gravità con suono e voce, **presa in carico**, diario, note rapide, **chiusura con esito**,
  sollecito automatico se nessuno lo prende in carico.
- Scheda impianto: procedura, parola d'ordine, rubrica da chiamare, mappa, telecamere, **partizioni e zone**,
  utenti della centrale, orari di apertura (mancato inserimento, disinserimento fuori orario), avvisi temporanei.
- Stato in tempo reale di ogni impianto e partizione (inserito, parziale, disinserito, non in linea, in test).
- Invio **pattuglie** con tempi di arrivo, **report** con CSV e stampa, registro attività degli operatori,
  backup giornaliero del database.
- Notifiche **push** (iPhone, Android, PC), **Telegram** ed **email**.
- **Sinottico** in sola visione per monitor e TV, anche senza login tramite una chiave dedicata.

**App**
- **Web app installabile** su iPhone, Android e PC (Edge/Chrome → *Installa app*): icona, badge con gli allarmi,
  notifiche push.
- **App per Windows** (`windows/Alarmio.exe`): finestra propria, icona vicino all'orologio, avvio con Windows,
  riapre la finestra se viene chiusa per sbaglio. Si installa per l'utente, senza permessi di amministratore.

Il nome della vostra centrale si imposta in **Gestione → Centrale e notifiche** e compare in alto, nella pagina di
accesso e nelle notifiche.

## Installazione veloce

Su un server o VPS Linux (Ubuntu, Debian…), un solo comando: installa Docker se manca, scarica Alarmio in
`/opt/alarmio`, crea la configurazione, avvia tutto e stampa la password del primo amministratore.

```bash
curl -fsSL https://raw.githubusercontent.com/ALARMIO_OWNER/alarmio/main/install.sh | sudo bash
```

Con HTTPS e ricezione email (il dominio deve già puntare all'IP del server):

```bash
curl -fsSL https://raw.githubusercontent.com/ALARMIO_OWNER/alarmio/main/install.sh | sudo bash -s -- --domain allarmi.tuodominio.it --email
```

Rilanciato più tardi, lo stesso comando aggiorna Alarmio senza toccare configurazione e dati.

## Installazione manuale (server Linux con Docker)

Serve un server o VPS con Docker e il plugin `compose` (es. Ubuntu 24.04+).

```bash
git clone https://github.com/ALARMIO_OWNER/alarmio.git
cd alarmio
mkdir -p config && cp config.example.toml config/config.toml     # e adattalo
sudo docker compose up -d --build
sudo docker exec -it siaip python -m siaip.admin add admin --role admin   # primo amministratore
```

La pagina è su `http://IP-DEL-SERVER:8080`. Per l'accesso da internet con HTTPS (certificato Let's Encrypt
automatico con Caddy) crea un file `.env`:

```bash
COMPOSE_PROFILES=https
DOMAIN=allarmi.tuodominio.it
WEB_PORT=8080
```

e in `config/config.toml` metti `[web] host = "127.0.0.1"`, poi `sudo docker compose up -d`.
In alternativa c'è lo script guidato `sudo bash deploy/install-docker.sh --domain allarmi.tuodominio.it`.

### Porte

| Porta | Protocollo | A cosa serve | Da internet |
|---|---|---|---|
| 10001 | TCP e UDP | centrali d'allarme (SIA DC-09) | sì, se ci sono centrali fuori sede |
| 443 / 80 | TCP | pagina in HTTPS / rinnovo del certificato | sì |
| 587 | TCP | email da telecamere e NVR (STARTTLS) | sì, se usi la ricezione email |
| 465 | TCP | email con SSL/TLS diretto | facoltativa |
| 8080 | TCP | pagina in rete locale | **no** |
| 22 | TCP | SSH | solo con chiave |

Molti provider bloccano la porta 25: usa la 587.

## Configurazione

Tutto quello che riguarda clienti, zone, utenti e notifiche si gestisce dalla pagina. Nel file
`config/config.toml` (vedi [config.example.toml](config.example.toml)) restano solo porte e opzioni del server:

- `[receiver]`: porta SIA, TCP/UDP, account non registrati;
- `[web]`: indirizzo, IP fidati, `monitor_key` per il sinottico senza login (`/sinottico?k=CHIAVE`);
- `[storage]`: database e giorni di conservazione;
- `[smtp]`: ricezione email (`enabled = true`, porte, dimensione massima).

### Centrale d'allarme

| Parametro | Valore |
|---|---|
| Protocollo | SIA DC-09 (SIA IP), formato SIA-DCS o Contact ID |
| Indirizzo / porta | dominio o IP del server, `10001`, TCP o UDP |
| Account | lo stesso della scheda impianto |
| Cifratura | AES con la chiave della scheda impianto (consigliata) |
| Supervisione | ogni 1–10 minuti |

### Telecamere e NVR (email)

Nella scheda impianto premi **Crea password**, poi nel dispositivo: server = dominio della centrale,
porta `587` (STARTTLS) o `465` (SSL/TLS), autenticazione sì, utente = account dell'impianto, password generata,
mittente e destinatario qualsiasi, «allega immagine» attivo.

### Monitor sinottico (Raspberry Pi)

```bash
sudo bash deploy/install-kiosk.sh "https://allarmi.tuodominio.it/sinottico?k=CHIAVE"
```

## App per Windows

```bat
windows\build.cmd
```

Compila `Alarmio.exe` con il compilatore C# incluso in Windows (nessun download). Al primo avvio chiede
l'indirizzo della centrale (o lo legge da un file `alarmio-url.txt` accanto all'exe) e propone l'installazione.
Usa il motore di Microsoft Edge, già presente in Windows 10 e 11.

## Prove senza impianti

```bash
python3 tools/demo.py /tmp/alarmio-demo        # centrale dimostrativa con dati finti su http://127.0.0.1:8099
python3 tools/simula_centrale.py --port 10001  # invia un allarme SIA DC-09
python3 -m unittest discover -s tests          # test
```

## Struttura

| Percorso | Contenuto |
|---|---|
| `siaip/dc09.py` | protocollo DC-09: frame, CRC, AES, ACK/NAK |
| `siaip/smtp.py` | ricevitore email con foto |
| `siaip/codes.py` | codici SIA e Contact ID in italiano |
| `siaip/server.py` | ricevitore, supervisione, API web e WebSocket |
| `siaip/store.py` | database SQLite |
| `siaip/static/` | pagina web, sinottico e web app (nessuna dipendenza esterna) |
| `windows/` | app per Windows |
| `deploy/` | Docker, Caddy, systemd, kiosk per Raspberry |
| `tools/` | demo e simulatore di centrale |

## Sicurezza

- Password con hash scrypt, sessioni con cookie HttpOnly, protezione CSRF, blocco dopo troppi tentativi.
- Ruoli: amministratore, operatore, monitor (sola visione).
- Su internet: HTTPS, AES sulle centrali, «Accetta centrali non registrate» spento.
- Non pubblicare mai `config/`, `data/` e `.env`: contengono chiavi e dati dei clienti (sono già in `.gitignore`).

---

Alarmio · Copyright © 2026 CA-RN.COM · Tutti i diritti riservati
