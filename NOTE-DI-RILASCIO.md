# Note di rilascio

## Vegl-IO 1.3.0 — Guardie

Con questa versione Vegl-IO segue anche le guardie giurate: l'app sul loro telefono, la posizione in
tempo reale, la mappa, l'allarme mandato alla pattuglia più vicina, i giri ronda e i turni.
Escono anche le prime app installabili (sala operativa e guardie) e il firmware del monitor da 7 pollici.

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
  salva la prima guardia che arriva sul posto con l'app.
- **Chat** con ogni guardia, con suono e numero di messaggi da leggere. La guardia può mandare foto dal posto.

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

**Altro**
- Sinottico più chiaro: numero di allarmi, partizioni e stato scritti per esteso, «In prova» al posto di TEST.
- Monitor abbinati: per ognuno si possono attivare lo stato dei servizi e le guardie in servizio
  (spenti di serie).

### App Vegl-IO Guardie 1.0 (Android, iPhone in preparazione)

- Inizio e fine servizio. La posizione si manda **solo durante il servizio**: ogni 10 secondi, ogni 5
  durante un intervento.
- Interventi: notifica che suona anche a schermo spento finché non si accetta, poi *Accetta*,
  *Sono arrivato* e rapporto finale.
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

### Aggiornare

- **Server**: rilancia `install.sh` o `docker compose up -d --build --remove-orphans`. Le tabelle nuove
  si creano da sole; clienti, zone, eventi e utenti restano com'erano.
- **Guardie**: crea un utente per ogni guardia nel gruppo **Guardie** e installa l'app sul suo
  telefono. Sul telefono togli il risparmio batteria per l'app, altrimenti Android può fermare la
  posizione a schermo spento.
- **Impianti**: aggiungi la posizione nella scheda del cliente, così compaiono sulla mappa e la
  pattuglia più vicina si calcola bene.
- Le app delle guardie di prova installate prima funzionano ancora, ma senza i turni: aggiornale.
