<div align="center">

<img src="siaip/static/icon-512.png" alt="Alarmio" width="120">

# Alarmio

### Centrale di ricezione allarmi e centrale operativa, gratuita

Riceve gli allarmi dalle centrali in **SIA DC-09** e dalle **telecamere via email con le foto**,<br>
e li fa gestire agli operatori da **browser, telefono e PC**.

[![Gratuito](https://img.shields.io/badge/licenza-gratuita-2ea44f?style=flat-square)](LICENSE)
[![Release](https://img.shields.io/github/v/release/ca-rn/alarmio?style=flat-square&label=versione&color=10302a)](https://github.com/ca-rn/alarmio/releases/latest)
[![Docker](https://img.shields.io/badge/Docker-pronto-2496ED?style=flat-square&logo=docker&logoColor=white)](#-installazione)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](#)
[![Windows](https://img.shields.io/badge/app-Windows-0078D4?style=flat-square&logo=windows&logoColor=white)](https://github.com/ca-rn/alarmio/releases/latest)

[**Installazione**](#-installazione) · [**Funzioni**](#-funzioni) · [**Configurazione**](#%EF%B8%8F-configurazione) · [**App**](#-app) · [**Licenza**](#-licenza)

</div>

---

## ✨ In breve

<table>
<tr>
<td width="50%" valign="top">

**📡 Riceve**
- centrali d'allarme **SIA DC-09** (SIA-DCS, Contact ID), anche cifrate **AES**
- **email con foto** da telecamere e NVR di qualsiasi marca
- supervisione: avvisa se un impianto non si fa sentire

</td>
<td width="50%" valign="top">

**🧑‍💼 Gestisce**
- allarmi in ordine di gravità, con suono, presa in carico ed esito
- schede impianto con procedure, rubrica, zone e partizioni
- pattuglie, report, registro attività, backup automatici

</td>
</tr>
<tr>
<td valign="top">

**📱 Ovunque**
- pagina web per PC e telefono, installabile come app
- **notifiche push** su iPhone, Android e PC
- app per **Windows** e monitor **sinottico** per la sala

</td>
<td valign="top">

**🔒 Sicuro**
- HTTPS automatico con Let's Encrypt
- utenti con ruoli, blocco dei tentativi, registro di tutto
- i dati restano sul **tuo** server

</td>
</tr>
</table>

```
 Centrali d'allarme ── SIA DC-09 · porta 10001 ──┐
                                                  ├──►  Alarmio  ──►  operatori: browser · app Windows · iPhone/Android
 Telecamere e NVR ──── email + foto · porta 587 ─┘   (Docker)    ──►  monitor sinottico in sala
```

---

## 🚀 Installazione

Su un server o VPS **Linux** (Ubuntu, Debian…) basta un comando. Installa Docker se manca, scarica Alarmio,
lo avvia e alla fine **mostra la password del primo amministratore**.

```bash
curl -fsSL https://raw.githubusercontent.com/ca-rn/alarmio/main/install.sh | sudo bash
```

Con **HTTPS** e **ricezione email** (il dominio deve già puntare all'IP del server):

```bash
curl -fsSL https://raw.githubusercontent.com/ca-rn/alarmio/main/install.sh | sudo bash -s -- --domain allarmi.tuodominio.it --email
```

Per **aggiornare** si rilancia lo stesso comando: configurazione e dati restano.

<details>
<summary><b>Installazione manuale con Docker</b></summary>

```bash
git clone https://github.com/ca-rn/alarmio.git
cd alarmio
mkdir -p config && cp config.example.toml config/config.toml
sudo docker compose up -d --build
sudo docker exec -it siaip python -m siaip.admin add admin --role admin
```

Per l'HTTPS crea un file `.env` con

```ini
COMPOSE_PROFILES=https
DOMAIN=allarmi.tuodominio.it
WEB_PORT=8080
```

metti `host = "127.0.0.1"` nella sezione `[web]` di `config/config.toml` e rilancia `sudo docker compose up -d`.

</details>

<details>
<summary><b>Porte da aprire</b></summary>

| Porta | Protocollo | A cosa serve | Da internet |
|:--|:--|:--|:--|
| `10001` | TCP e UDP | centrali d'allarme (SIA DC-09) | ✅ se hai centrali fuori sede |
| `443` · `80` | TCP | pagina in HTTPS · rinnovo del certificato | ✅ |
| `587` | TCP | email da telecamere (STARTTLS) | ✅ se usi le email |
| `465` | TCP | email con SSL/TLS | facoltativa |
| `8080` | TCP | pagina in rete locale | ❌ |

> [!TIP]
> Molti provider bloccano la porta 25: usa la **587**. Se il server ha un firewall nel pannello del provider, apri lì le stesse porte.

</details>

---

## 🧩 Funzioni

<details open>
<summary><b>Ricezione</b></summary>

- **SIA DC-09** su TCP e UDP: `SIA-DCS`, `ADM-CID` (Contact ID) e `NULL`, con controllo CRC, ACK/NAK e duplicati scartati
- cifratura **AES-128/192/256** con una chiave diversa per ogni impianto
- **email da qualsiasi marca** (Hikvision, Dahua, Uniview, Axis, centrali con modulo email…): ogni impianto ha il suo
  utente e password; l'email diventa un evento (movimento, intrusione, manomissione, guasto, incendio, prova) e le
  **foto allegate** si vedono nella scheda dell'allarme
- blocco automatico di chi manda dati non validi

</details>

<details open>
<summary><b>Centrale operativa</b></summary>

- allarmi in ordine di gravità con suono e voce, **presa in carico**, diario, note rapide, **chiusura con esito**
- sollecito automatico se nessuno prende in carico un allarme
- scheda impianto: procedura, parola d'ordine, rubrica, mappa, **zone e partizioni**, utenti della centrale, orari
  (mancato inserimento, disinserimento fuori orario), avvisi temporanei
- stato in tempo reale di impianti e partizioni: inserito, parziale, disinserito, non in linea, in test
- invio **pattuglie**, **report** con CSV e stampa, registro attività, backup giornaliero
- notifiche **push**, **Telegram** ed **email**
- il **nome della tua centrale** compare in alto, nella pagina di accesso e nelle notifiche

</details>

---

## ⚙️ Configurazione

Clienti, zone, utenti e notifiche si gestiscono **dalla pagina**. Il file `config/config.toml`
([esempio](config.example.toml)) contiene solo le opzioni del server: porte, IP fidati, chiave del sinottico, email.

<details>
<summary><b>Centrale d'allarme</b></summary>

| Parametro | Valore |
|:--|:--|
| Protocollo | SIA DC-09 (SIA IP), formato SIA-DCS o Contact ID |
| Indirizzo · porta | dominio o IP del server · `10001`, TCP o UDP |
| Account | lo stesso della scheda impianto |
| Cifratura | AES con la chiave della scheda impianto (consigliata) |
| Supervisione | ogni 1–10 minuti |

</details>

<details>
<summary><b>Telecamere e NVR (email)</b></summary>

Nella scheda impianto premi **Crea password**, poi nel dispositivo imposta:

| Campo | Valore |
|:--|:--|
| Server SMTP | il dominio della centrale |
| Porta | `587` (STARTTLS) oppure `465` (SSL/TLS) |
| Utente | l'account dell'impianto |
| Password | quella generata |
| Allega immagine | attivo |

</details>

<details>
<summary><b>Monitor sinottico (Raspberry Pi)</b></summary>

```bash
sudo bash deploy/install-kiosk.sh "https://allarmi.tuodominio.it/sinottico?k=CHIAVE"
```

La chiave è `monitor_key` in `config/config.toml`: il monitor mostra lo stato degli impianti senza fare login
e senza poter modificare nulla.

</details>

---

## 💻 App

| | |
|:--|:--|
| **Windows** | scarica [Alarmio-Windows.zip](https://github.com/ca-rn/alarmio/releases/latest), estrai e avvia `Alarmio.exe`: chiede l'indirizzo della centrale e si installa senza permessi di amministratore |
| **iPhone · Android** | apri la pagina e scegli *Aggiungi alla schermata Home*; attiva le notifiche dal menu utente |
| **PC (Edge · Chrome)** | pulsante *Installa app* in alto nella pagina |

<details>
<summary><b>Compilare l'app Windows</b></summary>

```bat
windows\build.cmd
```

Usa il compilatore C# già presente in Windows: nessun download.

</details>

---

## 🧪 Provare senza impianti

```bash
python3 tools/demo.py /tmp/alarmio-demo        # centrale dimostrativa con dati finti su http://127.0.0.1:8099
python3 tools/simula_centrale.py --port 10001  # invia un allarme SIA DC-09
python3 -m unittest discover -s tests          # test
```

<details>
<summary><b>Struttura del progetto</b></summary>

| Percorso | Contenuto |
|:--|:--|
| `siaip/dc09.py` | protocollo DC-09: frame, CRC, AES, ACK/NAK |
| `siaip/smtp.py` | ricevitore email con foto |
| `siaip/server.py` | ricevitore, supervisione, API web e WebSocket |
| `siaip/store.py` | database SQLite |
| `siaip/static/` | pagina web, sinottico e web app |
| `windows/` | app per Windows |
| `deploy/` | Docker, Caddy, systemd, kiosk per Raspberry |
| `tools/` | demo e simulatore di centrale |

</details>

---

## 📄 Licenza

**Alarmio è gratuito.** Puoi installarlo e usarlo senza costi, anche per lavoro, per tutte le centrali e gli
impianti che vuoi, e puoi modificarlo.

| ✅ Puoi | ❌ Non puoi |
|:--|:--|
| usarlo gratis, anche per la tua attività | venderlo o farlo pagare come prodotto |
| modificarlo per le tue esigenze | togliere il nome Alarmio e il copyright CA-RN.COM |
| condividerlo gratis, citando questo repository | presentarlo come opera tua |
| farti pagare installazione, assistenza e servizi | usare i nomi Alarmio e CA-RN.COM per altri prodotti |

Testo completo in [LICENSE](LICENSE). Alarmio è fornito senza garanzie: chi lo usa per ricevere allarmi deve
verificarne il funzionamento e prevedere sistemi di riserva.

<div align="center">

---

**Alarmio** · © 2026 [CA-RN.COM](https://ca-rn.com)

</div>
