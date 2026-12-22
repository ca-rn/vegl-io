# Note di rilascio

Tutte le versioni, dalla più recente. Il sistema si è chiamato **Alarmio** (1.0), poi **Veglio**
(1.1 e 1.2) e ora **Vegl-IO**.

| Versione | Data | In breve |
|---|---|---|
| [1.3.0](#vegl-io-130--guardie) | 22 dicembre 2026 | guardie, mappa, turni, rapporto al cliente, posizione dall'indirizzo, codice di riserva, app native, monitor ESP32 |
| [1.2.0](#veglio-120--sicurezza-e-ridondanza) | 21 dicembre 2026 | gruppi e permessi, doppia verifica, ricevitore separato, riserva, NIS2 e ISO 27001 |
| [1.1.0](#veglio-110--sala-operativa) | 21 dicembre 2026 | nuovo nome Veglio, grafica da sala operativa, demo online, app Windows nuova, licenza gratuita |
| [1.0.0](#alarmio-100--prima-versione) | 21 dicembre 2026 | prima versione: ricezione SIA DC-09 ed email, centrale operativa web |

## Vegl-IO 1.3.0 — Guardie

Con questa versione Vegl-IO segue anche le guardie giurate: l'app sul loro telefono, la posizione in
tempo reale, la mappa, l'allarme mandato alla pattuglia più vicina, i giri ronda e i turni.
Arrivano anche il firmware del monitor da 7 pollici e il codice delle app per sala e guardie: i file
installabili saranno pubblicati a parte.

### Pannello web

**Guardie e interventi**
- Nuova sezione **Guardie**: chi è in servizio, dove si trova, che intervento sta facendo.
- Dalla scheda dell'allarme si manda una guardia. Le guardie sono in ordine di distanza dall'impianto;
  per chi non può andare c'è scritto il motivo. Il pulsante **Manda alla più vicina** fa tutto con un tocco.
- **Invio automatico della pattuglia** (spento di serie, in *Impostazioni*): l'allarme appena arrivato
  va alla guardia libera più vicina. Se non lo accetta entro i minuti scelti passa alla successiva,
  al massimo tre volte. Non parte mai per impianti in prova, allarmi arrivati in ritardo, impianti che
  hanno già una pattuglia o sul nodo di riserva in attesa; quando non può, lo scrive nelle note.
- Nella scheda del cliente c'è la **posizione dell'impianto** (latitudine e longitudine). Se manca, la
  **calcola da sola dall'indirizzo** (con OpenStreetMap, a cui vanno solo via e città, uno alla volta e
  con i risultati salvati) oppure col pulsante *Trova la posizione dall'indirizzo*. La prima guardia
  arrivata sul posto la corregge col GPS. Una posizione scritta a mano non viene mai cambiata. Il
  servizio si cambia o si spegne in *Impostazioni → Posizione degli impianti*.
- **Codice chiave** nella scheda del cliente: la guardia lo vede solo dopo aver accettato l'intervento,
  e sparisce quando lo conclude.
- Quando una guardia **chiede una macchina di supporto**, la sala ha un avviso con suono, una nota
  nell'allarme e le notifiche sui canali attivi.
- **Chat** con ogni guardia, con suono e numero di messaggi da leggere. La guardia può mandare foto dal posto.

**Rapporto d'intervento al cliente**
- Nella scheda del cliente si scrivono gli indirizzi email e i numeri per SMS e WhatsApp a cui mandare il rapporto.
- Nella scheda dell'allarme il riquadro **Rapporto al cliente** prepara il testo: impianto, allarme, orari
  della guardia, rapporto della guardia ed esito. L'operatore lo rivede e lo cambia, sceglie i
  destinatari e le foto da allegare all'email, poi lo manda. Ogni invio, riuscito o no, resta
  nella cronologia.
- Si può mandare solo ai recapiti della scheda del cliente. Il rapporto non contiene mai la parola d'ordine,
  la procedura, il codice chiave o il nome della guardia.
- **Invio automatico** (scelta per ogni cliente): il rapporto parte da solo quando si chiude un allarme
  con l'intervento concluso. Una volta sola, mai per impianti in prova.
- Le email usano il server SMTP delle impostazioni. SMS e WhatsApp passano da un account
  [Twilio](https://www.twilio.com/) (*Impostazioni → SMS e WhatsApp*). Per scrivere su WhatsApp a chi non
  ha scritto nelle ultime 24 ore serve un modello di messaggio approvato. Senza Twilio, la scheda offre i
  collegamenti per mandare il messaggio dal proprio telefono o PC.

**Mappa**
- Nuova vista **Mappa**: le guardie in servizio con il cerchio di precisione del telefono, verdi se
  libere e arancioni se impegnate, sbiadite se la posizione è vecchia.
- Gli impianti con la posizione; quelli in allarme lampeggiano. Dal segnaposto si apre l'allarme o la
  scheda dell'impianto.
- Il percorso delle ultime 2 ore di una guardia; la mappa si aggiorna da sola.
- Scritta da zero, senza librerie esterne. Usa le mappe di OpenStreetMap; il servizio si cambia in
  *Impostazioni → Mappa delle guardie* ed è l'unico indirizzo esterno da cui la pagina carica immagini.

**Turni**
- Nuova vista **Turni**: la settimana con le guardie per riga e le ore di ognuna.
- Turni tipo 6–14, 14–22 e 22–6 (quello di notte finisce il giorno dopo), con zona e note per la guardia.
- **Invia i turni** li manda sull'app delle guardie. Per ogni turno si vede *Da inviare*, *Inviato* o
  *Visto*. Un turno cambiato dopo l'invio torna da inviare.
- Per i turni già iniziati si vede l'inizio vero del servizio: in orario, in ritardo o non iniziato.
- **Copia nella settimana dopo**, senza sovrapposizioni. Creazioni, modifiche, invii e copie finiscono
  nel registro attività.

**Giri ronda**
- Giri con punti di controllo QR da stampare, fascia oraria e giorni.
- Avviso in centrale per un giro saltato, non finito in tempo o finito con punti mancanti.

**Accesso**
- **Codice di riserva**: chi non ha a portata il telefono con l'app di autenticazione può farsi mandare
  un codice di 6 cifre per email, SMS o WhatsApp. Le regole:
  - vale 5 minuti;
  - al massimo 3 codici per accesso e 6 all'ora;
  - il recapito compare mascherato;
  - ogni invio finisce nel registro attività.
  I recapiti li imposta l'amministratore nella scheda utente o l'utente stesso nel profilo, con la password.
  Si spegne in *Gestione → Sicurezza*. Un codice per SMS è meno sicuro dell'app: per gli amministratori
  meglio l'app e i codici di recupero.

**Altro**
- Sinottico più chiaro: numero di allarmi, partizioni e stato scritti per esteso, «In prova» al posto di TEST.
- Monitor abbinati: per ognuno si possono attivare lo stato dei servizi e le guardie in servizio
  (spenti di serie).

### App Vegl-IO Guardie 1.0 (Android, iPhone in preparazione)

- Inizio e fine servizio. La posizione si manda **solo durante il servizio**: ogni 10 secondi, ogni 5
  durante un intervento.
- Interventi: notifica che suona anche a schermo spento finché non si accetta, poi *Accetta*,
  *Sono arrivato* e rapporto finale.
- **Rapporto più veloce**: frasi pronte da toccare (si cambiano in *Impostazioni → Rapporto della
  guardia*) e due parole in più se servono. A fine intervento la guardia **firma col dito**; la firma
  resta tra le immagini dell'allarme.
- **Chiedi una macchina di supporto** durante l'intervento, con il motivo.
- **Codice chiave** ben visibile a intervento accettato e **referenti da chiamare** con un tocco.
- Giri ronda con lettura dei QR; il QR giusto si riconosce anche senza rete.
- Chat con la sala e foto dal posto.
- **I miei turni**: il turno in corso o il prossimo nella schermata principale e un avviso quando ne
  arrivano di nuovi.
- **Funziona senza rete**: tutto resta in coda sul telefono e parte, in ordine e una volta sola,
  quando la rete torna.
- **Cambia centrale** dal menu.

### App Vegl-IO sala operativa 1.0 (Android, Windows, Mac; iPhone in preparazione)

- Allarmi in tempo reale, presa in carico e chiusura, ricerca negli eventi.
- Invio di guardie e pattuglie dalla scheda allarme; guardie, giri ronda e chat con le guardie.
- Scheda impianto con rubrica e mappa; stato del sistema.
- **Cambia centrale** dal menu.

### Monitor ESP32 da 7 pollici 0.2

- Firmware per lo schermo VIEWE UEDX80480070E-WB-A: impianti, servizi, guardie e impostazioni.
- Configurazione dal telefono: ci si collega alla rete Wi-Fi del monitor, si sceglie il Wi-Fi e si
  incolla il link di abbinamento creato in *Gestione → Monitor*.
- Collegamento solo in HTTPS con certificato verificato; il monitor legge e basta, non comanda nulla.
- Istruzioni in [monitor/README.md](monitor/README.md).

### Sicurezza e privacy

- Nuovo gruppo **Guardie**: ogni guardia vede solo i propri interventi, giri e turni.
- Le posizioni si cancellano dopo 30 giorni e la chat dopo 180 (si cambiano in *Impostazioni*).
- Le posizioni delle guardie non compaiono mai sul sinottico senza accesso.
- Chi segue solo alcuni impianti vede i loro giri, ma non le posizioni delle guardie.

> **Prima di dare l'app alle guardie.** La posizione dei dipendenti è un controllo a distanza: servono
> l'accordo sindacale o l'autorizzazione dell'Ispettorato (Statuto dei Lavoratori, art. 4) e
> un'informativa privacy alle guardie (GDPR). Vegl-IO raccoglie la posizione solo in servizio, ma
> queste regole valgono lo stesso.

### Nome, aspetto e solidità

- Il sistema si chiama **Vegl-IO** ovunque: pagine, messaggi, app e documentazione. Marchio nuovo con il
  simbolo di accensione I/O; icone del sito e delle app rifatte.
- Cruscotto ridisegnato: quattro spie in alto (allarmi da gestire, impianti in linea, inseriti, eventi
  di oggi), la coda degli allarmi, gli ultimi eventi senza doppioni e le consegne del turno a lato.
- Allarmi, registro e report come tabelle compatte, che sul telefono diventano schede. Un solo stile,
  scuro o chiaro; le animazioni si riducono se il sistema lo chiede, ma i lampeggi degli allarmi restano.
- Doppia verifica: il QR ora si legge sempre e l'attivazione è guidata in tre passaggi, con accesso
  con codice di recupero e codici da copiare, scaricare o stampare.
- Ricevitore più robusto:
  - rifiuta i messaggi troppo grandi e quelli in chiaro dagli impianti con chiave AES;
  - riconosce i doppioni anche dal contenuto;
  - un messaggio UDP non valido non blocca più l'indirizzo, che potrebbe essere falso.
- Nessun allarme perso: il messaggio si conferma alla centrale d'allarme solo dopo averlo salvato, e
  un errore dopo il salvataggio (notifiche, schermate) non crea doppioni.
- Accessi più stretti:
  - i codici sbagliati della doppia verifica si contano per utente e per indirizzo;
  - chi gestisce gli utenti non può dare permessi che non ha;
  - le connessioni in tempo reale si chiudono all'uscita, al cambio password e alla revoca di un monitor;
  - i file CSV sono protetti dalle formule di Excel.
- Gli utenti che nelle versioni vecchie avevano il ruolo «monitor» passano al gruppo **Consultazione**.

### Aggiornare

- **Server**: rilancia `install.sh` o `docker compose up -d --build --remove-orphans`. Le tabelle nuove
  si creano da sole; clienti, zone, eventi e utenti restano com'erano.
- **Guardie**: crea un utente per ogni guardia nel gruppo **Guardie** e installa l'app sul suo
  telefono. Sul telefono togli il risparmio batteria per l'app, altrimenti Android può fermare la
  posizione a schermo spento.
- **Impianti**: al primo avvio, per i clienti senza posizione, via e città vengono mandate a
  OpenStreetMap per calcolarla (solo l'indirizzo, nessun altro dato). Se non vuoi, spegni il calcolo
  in *Impostazioni* subito dopo l'aggiornamento, oppure metti la posizione a mano nella scheda.
- Le app delle guardie di prova installate prima funzionano ancora, ma senza turni, scelte rapide,
  supporto e firma: aggiornale.
- **Rapporto al cliente e codice di riserva**: per le email basta il server SMTP già impostato; per SMS e
  WhatsApp inserisci i dati Twilio in *Impostazioni*. Poi aggiungi i recapiti nelle schede dei clienti e degli utenti.

---

## Veglio 1.2.0 — Sicurezza e ridondanza

*21 dicembre 2026*

### Utenti e accessi
- Gruppi di utenti con 18 permessi e la scelta degli impianti visibili. Gruppi pronti: Amministratori,
  Capiturno, Operatori, Tecnici, Consultazione.
- Doppia verifica con app di autenticazione e codici di recupero, obbligatoria per chi amministra.
- Il sinottico si apre solo dopo l'accesso o da un monitor abbinato con un link usabile una volta sola
  e revocabile.

### Ricezione e ridondanza
- Ricevitore SIA DC-09 separato (`veglio-rx`) con coda: se la centrale è ferma, gli allarmi aspettano
  e arrivano dopo.
- Porte modificabili dalla pagina e ricevitori di backup su altri server (`install.sh ricevitore URL CHIAVE`).
- Nodo di riserva che copia la centrale, subentra se si ferma e poi restituisce gli allarmi ricevuti.

### Backup
- Ogni backup ha la sua impronta SHA-256; si può ricontrollare, reindicizzare, caricare e ripristinare
  (con una copia di sicurezza prima del ripristino), più la manutenzione del database.

### Sicurezza, NIS2 e ISO/IEC 27001
- Registro attività a catena di impronte, con verifica ed esportazione CSV.
- Registro incidenti con le scadenze NIS2 (24 ore, 72 ore, un mese) e incidenti rilevati in automatico.
- Revisione degli accessi, regole di sicurezza e pagina Conformità; guida in
  [docs/CONFORMITA.md](docs/CONFORMITA.md) e [SECURITY.md](SECURITY.md).

### Aggiornare
- Rilancia `install.sh`: parte anche il nuovo container `veglio-rx`.
- Al primo accesso gli amministratori attivano la doppia verifica.
- I monitor che usavano `?k=CHIAVE` continuano a funzionare e compaiono in *Gestione → Monitor*, dove
  si possono revocare.
- L'app Windows è la stessa della 1.1: la doppia verifica è nella pagina.

---

## Veglio 1.1.0 — Sala operativa

*21 dicembre 2026*

### Novità
- Il sistema si chiama **Veglio** (prima Alarmio). I vecchi indirizzi web rimandano al nuovo
  (impostazione `OLD_DOMAINS`).
- **Licenza d'uso gratuita**, anche professionale: si può modificare e condividere, ma non vendere, e
  vanno mantenuti nome e copyright. Prima era «tutti i diritti riservati». Vedi [LICENSE](LICENSE).
- **Grafica scura da sala operativa**, piatta, con colori di stato netti e numeri leggibili da lontano.
  Il riquadro in alto resta rosso finché ci sono allarmi aperti. Il tema chiaro resta disponibile.
- **Sinottico** ridisegnato per il monitor della sala e il Raspberry: ogni impianto è una spia.
- **App Windows in una finestra sua** (motore WebView2), senza barre del browser:
  - chiudendo la finestra resta vicino all'orologio e si riapre da sola al primo allarme nuovo;
  - la barra delle applicazioni lampeggia quando arriva un allarme;
  - sinottico a schermo intero dal menu dell'icona (Esc per uscire);
  - ricorda posizione e dimensioni; F11 per lo schermo intero.
- **Demo online** su GitHub Pages, con dati finti e senza account: https://ca-rn.github.io/vegl-io/
- Pagina GitHub rinnovata, con immagini e link alla demo.

### Aggiornare
- **Server**: rilancia il comando di installazione; configurazione e dati restano.
- **Windows**: chiudi l'app (icona vicino all'orologio → Esci), estrai `Veglio-Windows.zip` e avvia
  `Veglio.exe`: si installa sopra la versione precedente.

---

## Alarmio 1.0.0 — Prima versione

*21 dicembre 2026*

Prima versione pubblica: centrale di ricezione allarmi e centrale operativa web.

### Ricezione
- **SIA DC-09** su TCP e UDP (porta 10001): `SIA-DCS`, `ADM-CID` (Contact ID) e `NULL` (supervisione),
  controllo di CRC e lunghezza, cifratura **AES-128/192/256** per impianto, doppioni scartati.
- **Allarmi via email da qualsiasi marca** (telecamere, NVR, centrali con modulo email) sulle porte
  587 e 465: ogni impianto ha il suo utente e password, l'email diventa un evento e le **foto allegate**
  si vedono nella scheda dell'allarme.
- Supervisione per impianto e blocco automatico degli indirizzi che mandano dati non validi.

### Centrale operativa
- Allarmi in ordine di gravità con suono e voce, **presa in carico**, diario, note rapide,
  **chiusura con esito** e sollecito se nessuno prende in carico l'allarme.
- Scheda impianto: procedura, parola d'ordine, rubrica da chiamare, mappa, telecamere, **partizioni e
  zone**, utenti della centrale, orari di apertura (mancato inserimento, disinserimento fuori orario),
  avvisi temporanei.
- Stato in tempo reale di ogni impianto e partizione: inserito, parziale, disinserito, non in linea, in prova.
- Invio delle **pattuglie** con i tempi di arrivo, **report** con CSV e stampa, registro attività degli
  operatori, backup giornaliero del database.
- Notifiche **push** (iPhone, Android, PC), **Telegram** ed **email**.
- **Sinottico** in sola visione per monitor, TV e Raspberry.

### App
- **Web app installabile** su iPhone, Android e PC, con icona, numero degli allarmi e notifiche push.
- **App per Windows** (`Veglio-Windows.zip` nella release): finestra propria, icona vicino all'orologio,
  avvio con Windows, si installa senza permessi di amministratore.

### Installazione
Un solo comando su un server Linux: installa Docker se manca, crea la configurazione, avvia tutto e
stampa la password del primo amministratore. Con `--domain` attiva HTTPS con un certificato
automatico, con `--email` la ricezione delle email.

```bash
curl -fsSL https://raw.githubusercontent.com/ca-rn/vegl-io/main/install.sh | sudo bash
```
