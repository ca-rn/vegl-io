<div align="center">

<img src="siaip/static/icon-512.png" alt="Veglio" width="120">

# Veglio

### Centrale di ricezione allarmi e centrale operativa, gratuita

Riceve gli allarmi dalle centrali in **SIA DC-09** e dalle **telecamere via email con le foto**,
e li fa gestire agli operatori da **browser, telefono e PC**.

[![Gratuito](https://img.shields.io/badge/licenza-gratuita-2ea44f?style=flat-square)](LICENSE)
[![Release](https://img.shields.io/github/v/release/ca-rn/vegl-io?style=flat-square&label=versione&color=0e151c)](https://github.com/ca-rn/vegl-io/releases/latest)
[![Docker](https://img.shields.io/badge/Docker-pronto-2496ED?style=flat-square&logo=docker&logoColor=white)](#-installazione)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](#)
[![Windows](https://img.shields.io/badge/app-Windows-0078D4?style=flat-square&logo=windows&logoColor=white)](https://github.com/ca-rn/vegl-io/releases/latest)

[**▶ Prova la demo**](https://ca-rn.github.io/vegl-io/) · [**Installazione**](#-installazione) · [**Funzioni**](#-funzioni) · [**Configurazione**](#%EF%B8%8F-configurazione) · [**App**](#-app) · [**Licenza**](#-licenza)

<br>

<a href="https://ca-rn.github.io/vegl-io/"><img src="docs/img/cruscotto.png" alt="Il cruscotto di Veglio con un allarme incendio aperto" width="900"></a>

<sub>Il cruscotto: il riquadro in alto si accende di rosso finché ci sono allarmi aperti. <a href="https://ca-rn.github.io/vegl-io/">Provalo nel browser</a>, con dati finti.</sub>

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
                                                  ├──►  Veglio  ──►  operatori: browser · app Windows · iPhone/Android
 Telecamere e NVR ──── email + foto · porta 587 ─┘   (Docker)    ──►  monitor sinottico in sala
```

---

## 🖼️ Com'è fatto

<table>
<tr>
<td width="50%"><img src="docs/img/allarmi.png" alt="Elenco degli allarmi aperti"></td>
<td width="50%"><img src="docs/img/gestione-allarme.png" alt="Gestione di un allarme con le foto della telecamera"></td>
</tr>
<tr>
<td><b>Allarmi</b> in ordine di gravità: ogni riga ha il colore del tipo di evento e lampeggia finché nessuno la prende in carico.</td>
<td><b>Gestione dell'allarme</b>: procedura, parola d'ordine, foto della telecamera, pattuglia, cronologia ed esito.</td>
</tr>
<tr>
<td><img src="docs/img/sinottico.png" alt="Sinottico per il monitor della sala"></td>
<td><img src="docs/img/impianti.png" alt="Elenco degli impianti"></td>
</tr>
<tr>
<td><b>Sinottico</b> per il monitor della sala o un Raspberry: ogni impianto è una spia, senza login.</td>
<td><b>Impianti</b> con stato in tempo reale, inserimento e allarmi aperti.</td>
</tr>
</table>

<p align="center"><img src="docs/img/telefono.jpg" alt="Veglio sul telefono" width="260"><br><sub>Sul telefono, installabile come app con le notifiche push.</sub></p>

> [!NOTE]
> **Demo online:** [ca-rn.github.io/vegl-io](https://ca-rn.github.io/vegl-io/) apre la pagina vera con impianti e allarmi finti. Puoi prendere in carico e chiudere gli allarmi e scrivere nel diario, e ogni tanto ne arriva uno nuovo. Non serve un account e non viene salvato nulla.

---

## 🚀 Installazione

Su un server o VPS **Linux** (Ubuntu, Debian…) basta un comando. Installa Docker se manca, scarica Veglio,
lo avvia e alla fine **mostra la password del primo amministratore**.

```bash
curl -fsSL https://raw.githubusercontent.com/ca-rn/vegl-io/main/install.sh | sudo bash
```

Con **HTTPS** e **ricezione email** (il dominio deve già puntare all'IP del server):

```bash
curl -fsSL https://raw.githubusercontent.com/ca-rn/vegl-io/main/install.sh | sudo bash -s -- --domain allarmi.tuodominio.it --email
```

Per **aggiornare** si rilancia lo stesso comando: configurazione e dati restano.

<details>
<summary><b>Installazione manuale con Docker</b></summary>

```bash
git clone https://github.com/ca-rn/vegl-io.git
cd veglio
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
| **Windows** | scarica [Veglio-Windows.zip](https://github.com/ca-rn/vegl-io/releases/latest), estrai e avvia `Veglio.exe`. È una finestra sua, senza barre del browser. Chiede l'indirizzo della centrale e si installa senza permessi di amministratore. Chiudendo la finestra resta vicino all'orologio e al primo allarme nuovo si riapre da sola. Ha anche il sinottico a schermo intero. |
| **iPhone · Android** | apri la pagina e scegli *Aggiungi alla schermata Home*; attiva le notifiche dal menu utente |
| **PC (Edge · Chrome)** | pulsante *Installa app* in alto nella pagina |

<details>
<summary><b>Compilare l'app Windows</b></summary>

```bat
windows\build.cmd
```

Usa il compilatore C# già presente in Windows. Le librerie WebView2 di Microsoft (pacchetto NuGet `Microsoft.Web.WebView2`,
licenza in `windows/lib/LICENSE.txt`) sono già in `windows/lib`. Il motore WebView2 è incluso in Windows 10 e 11.

</details>

---

## 🧪 Provare senza impianti

```bash
python3 tools/demo.py /tmp/veglio-demo        # centrale dimostrativa con dati finti su http://127.0.0.1:8099
python3 tools/simula_centrale.py --port 10001  # invia un allarme SIA DC-09
python3 -m unittest discover -s tests          # test
```

La **demo online** si rigenera dalla centrale dimostrativa con `tools/pages_demo.py` (istruzioni nel file) e si
pubblica dalla cartella `docs/` con GitHub Pages.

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
| `tools/` | demo, simulatore di centrale, generatore della demo online |
| `docs/` | demo online (GitHub Pages) e immagini di questa pagina |

</details>

---

## 📄 Licenza

**Veglio è gratuito.** Puoi installarlo e usarlo senza costi, anche per lavoro, per tutte le centrali e gli
impianti che vuoi, e puoi modificarlo.

| ✅ Puoi | ❌ Non puoi |
|:--|:--|
| usarlo gratis, anche per la tua attività | venderlo o farlo pagare come prodotto |
| modificarlo per le tue esigenze | togliere il nome Veglio e il copyright CA-RN.COM |
| condividerlo gratis, citando questo repository | presentarlo come opera tua |
| farti pagare installazione, assistenza e servizi | usare i nomi Veglio e CA-RN.COM per altri prodotti |

Testo completo in [LICENSE](LICENSE). Veglio è fornito senza garanzie: chi lo usa per ricevere allarmi deve
verificarne il funzionamento e prevedere sistemi di riserva.

<div align="center">

---

**Veglio** · © 2026 [CA-RN.COM](https://ca-rn.com)

</div>
