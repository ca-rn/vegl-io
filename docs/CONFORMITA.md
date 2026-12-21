# Veglio, NIS2 e ISO/IEC 27001

Questo documento spiega quali misure di sicurezza offre Veglio, a quali requisiti della **direttiva NIS2**
(UE 2022/2555, recepita in Italia con il **D.Lgs. 138/2024**) e della norma **ISO/IEC 27001:2022** corrispondono,
e cosa resta a carico dell'organizzazione che lo usa.

> [!IMPORTANT]
> Un programma non rende conforme nessuno da solo. NIS2 e ISO 27001 chiedono un **sistema di gestione**: analisi dei
> rischi, politiche approvate dalla direzione, responsabilità, formazione, fornitori, verifiche periodiche. Veglio
> mette a disposizione le **misure tecniche** e le **registrazioni** che servono come evidenza. La pagina
> *Gestione → Sicurezza → Conformità* mostra in ogni momento quali sono a posto e quali no.

---

## 1. Dove si trova cosa

| Pagina | A cosa serve |
|:--|:--|
| *Gestione → Utenti e gruppi* | chi entra, cosa può fare, quali impianti vede, chi deve usare la doppia verifica |
| *Gestione → Monitor* | schermi del sinottico abbinati, revocabili uno per uno |
| *Gestione → Ricevitori* | ricevitori SIA principali e di backup, nodo di riserva, blocco degli indirizzi ostili |
| *Gestione → Backup* | copie giornaliere con impronta SHA-256, controllo, ripristino, manutenzione |
| *Gestione → Sicurezza → Conformità* | 20 controlli tecnici automatici e 10 misure organizzative da dichiarare, con riferimenti NIS2 e ISO |
| *Gestione → Sicurezza → Incidenti* | registro degli incidenti di sicurezza con le scadenze di notifica |
| *Gestione → Sicurezza → Revisione accessi* | elenco di utenti, gruppi, permessi, doppia verifica, ultimo accesso; esportazione CSV |
| *Gestione → Sicurezza → Regole di sicurezza* | doppia verifica obbligatoria, password, inattività, conservazione del registro, avviso di accesso, referente |
| *Gestione → Attività* | registro di tutte le azioni, verifica di integrità, esportazione CSV |

Il permesso **Sicurezza** (gruppo Amministratori, oppure un gruppo creato per il responsabile della sicurezza) dà
accesso a conformità e incidenti senza dover dare anche la gestione degli utenti o dei backup.

---

## 2. NIS2, articolo 21: misure di gestione dei rischi

| Art. 21 c.2 | Requisito | Cosa fa Veglio | Cosa fa l'organizzazione |
|:--|:--|:--|:--|
| **a** | politiche di analisi dei rischi e di sicurezza | pagina Conformità come base per l'analisi; misure organizzative dichiarate con data e riferimento | analisi dei rischi, politica di sicurezza approvata dalla direzione (art. 20) |
| **b** | gestione degli incidenti | registro incidenti con categoria, gravità, impatto, azioni, causa; incidenti aperti da soli per forza bruta, ricevitori o nodi fermi, registro o backup alterati; avvisi Telegram/email per gravità alta o critica | procedura di gestione (modello al punto 5), ruoli, reperibilità |
| **c** | continuità operativa, backup, gestione delle crisi | ricevitori separati con coda, ricevitori di backup, nodo di riserva che subentra, backup giornalieri controllati, ripristino con copia di sicurezza | piano di continuità, prova di ripristino almeno annuale, sito di riserva |
| **d** | sicurezza della catena di approvvigionamento | software con codice aperto e dipendenze minime (aiohttp, cryptography, segno) | valutazione di hosting, connettività, manutentori; clausole nei contratti |
| **e** | sicurezza nell'acquisizione, sviluppo e manutenzione, vulnerabilità | aggiornamento con un comando, test automatici, [SECURITY.md](../SECURITY.md) per le segnalazioni | aggiornare server e Veglio, seguire gli avvisi di sicurezza |
| **f** | valutazione dell'efficacia delle misure | controlli automatici in Conformità, verifica del registro, ricontrollo dei backup | audit interno, riesame della direzione |
| **g** | igiene informatica e formazione | password robuste, avviso di accesso personalizzabile | formazione di operatori e direzione |
| **h** | crittografia | HTTPS con HSTS (Caddy, Let's Encrypt), AES-128/192/256 per le centrali, password con PBKDF2-SHA256, chiavi dei ricevitori salvate solo come impronta | scegliere AES per tutte le centrali, proteggere il server |
| **i** | sicurezza del personale, controllo degli accessi, gestione degli asset | gruppi con 18 permessi e impianti visibili, utenti inattivi disattivati, revisione periodica degli accessi, monitor revocabili | ingresso, cambio mansione e uscita del personale; inventario degli asset |
| **j** | autenticazione a più fattori, comunicazioni protette | doppia verifica TOTP con codici di recupero, obbligatoria per chi amministra; cookie di sessione sicuri; chiusura per inattività | comunicazioni di emergenza protette (telefoni, radio) |

### Articolo 23: obblighi di notifica

Per un **incidente significativo** (spuntare la casella nell'incidente) Veglio calcola le scadenze e le segna in rosso
quando sono superate:

| Comunicazione al CSIRT Italia | Termine | Campo nell'incidente |
|:--|:--|:--|
| preallarme | **24 ore** dalla conoscenza dell'incidente | *Preallarme inviato il* |
| notifica dell'incidente | **72 ore** | *Notifica inviata il* |
| relazione finale | **un mese** dalla notifica | *Relazione finale il* |

La comunicazione vera e propria si fa sul portale dell'ACN / CSIRT Italia. Nel campo *Riferimento della
segnalazione* si annota il numero assegnato. Il referente e i suoi contatti si scrivono in *Regole di sicurezza*.

---

## 3. ISO/IEC 27001:2022, controlli dell'Allegato A

| Controllo | Titolo | In Veglio |
|:--|:--|:--|
| A.5.15 | Controllo degli accessi | gruppi con permessi e impianti visibili; nessun accesso senza login, monitor solo se abbinati |
| A.5.16 | Gestione delle identità | utenti nominativi; nomi riservati (`monitor`, `sistema`); utenti disattivabili senza perdere lo storico |
| A.5.17 | Informazioni di autenticazione | lunghezza minima configurabile (12 di serie), password comuni rifiutate, niente nome utente nella password |
| A.5.18 | Diritti di accesso | revisione accessi con esportazione e data dell'ultima revisione; disattivazione automatica degli inattivi |
| A.5.24–A.5.28 | Gestione degli incidenti | registro incidenti, rilevazione automatica, stato *da valutare → aperto → contenuto → chiuso*, causa e azioni |
| A.5.29, A.5.30 | Continuità e prontezza ICT | coda nei ricevitori, ricevitori di backup, nodo di riserva, ripristino da backup |
| A.5.33 | Protezione delle registrazioni | registro attività a catena di impronte SHA-256, conservato almeno 365 giorni (730 di serie) |
| A.8.2 | Diritti di accesso privilegiato | doppia verifica obbligatoria per chi ha permessi di amministrazione |
| A.8.5 | Autenticazione sicura | TOTP, blocco dopo tentativi falliti, sessioni a scadenza e chiuse per inattività, cookie `HttpOnly`, `SameSite`, `Secure` |
| A.8.13 | Backup delle informazioni | copia giornaliera, rotazione, impronta SHA-256, controllo di integrità, ripristino |
| A.8.14 | Ridondanza | ricevitori multipli e nodo di riserva |
| A.8.15 | Registrazione (logging) | ogni azione con utente, indirizzo e ora; esportazione CSV |
| A.8.16 | Attività di monitoraggio | supervisione di impianti, ricevitori e nodi; verifica notturna del registro; incidenti automatici |
| A.8.20 | Sicurezza delle reti | blocco automatico degli indirizzi ostili, limite di connessioni, centrali non registrate rifiutabili |
| A.8.24 | Uso della crittografia | TLS, AES per le centrali, hash delle password e delle chiavi |
| A.8.32 | Gestione dei cambiamenti | aggiornamento con un comando, versioni pubblicate, test automatici |

Restano all'organizzazione le clausole 4–10 della norma (contesto, leadership, pianificazione, supporto, attività
operative, valutazione delle prestazioni, miglioramento) e i controlli organizzativi, sul personale e fisici
dell'Allegato A che non dipendono dal software.

---

## 4. Misure organizzative da dichiarare

In *Conformità* le dieci righe «Da dichiarare» si confermano con **Dichiara**, aggiungendo il riferimento al
documento (es. «DVR sicurezza rev. 3 del 10/01/2026, approvato dal CdA»). La dichiarazione scade dopo un anno e
resta nel registro attività.

| Misura | NIS2 | ISO 27001 |
|:--|:--|:--|
| Analisi dei rischi e politiche approvate dalla direzione | art. 21 c.2 a; art. 20 | 6.1, A.5.1 |
| Piano di continuità e prova di ripristino | art. 21 c.2 c | A.5.29, A.5.30 |
| Sicurezza dei fornitori e contratti | art. 21 c.2 d | A.5.19–A.5.22 |
| Aggiornamenti e gestione delle vulnerabilità | art. 21 c.2 e | A.8.8, A.8.9 |
| Verifica periodica dell'efficacia | art. 21 c.2 f | 9.2, 9.3, A.5.35 |
| Formazione del personale e della direzione | art. 21 c.2 g; art. 20 | A.6.3 |
| Ingresso, cambio mansione e uscita del personale | art. 21 c.2 i | A.6.1, A.6.5, A.5.18 |
| Inventario di server, ricevitori, monitor e dati | art. 21 c.2 i | A.5.9 |
| Sicurezza fisica della sala e dei server | art. 21 c.2 i | A.7.1–A.7.4 |
| Registrazione sulla piattaforma ACN e punto di contatto | art. 3, art. 27 | A.5.5 |

---

## 5. Modelli da adattare

### 5.1 Politica di controllo degli accessi (estratto)

1. Ogni persona ha un utente nominativo; gli utenti non si condividono.
2. I permessi si assegnano solo tramite i gruppi, con il minimo necessario alla mansione.
3. Chi ha permessi di amministrazione usa la doppia verifica; i codici di recupero si conservano in cassaforte o in
   un gestore di password aziendale.
4. All'uscita di una persona il responsabile disattiva l'utente lo stesso giorno.
5. Ogni sei mesi il responsabile della sicurezza esegue la *Revisione accessi*, esporta il CSV, lo archivia e preme
   *Revisione eseguita*.
6. I monitor del sinottico si abbinano solo da *Gestione → Monitor* e si revocano quando lo schermo viene spostato o
   dismesso.

### 5.2 Procedura di gestione degli incidenti di sicurezza

| Fase | Chi | Cosa |
|:--|:--|:--|
| Rilevazione | operatore, Veglio | un incidente automatico arriva con stato *Da valutare* e un avviso; chi nota un problema lo registra con *+ Registra incidente* |
| Valutazione (entro 4 ore) | responsabile sicurezza | gravità, categoria, impatto; decide se è **significativo** (interruzione grave del servizio, perdite economiche rilevanti, danni a terzi) |
| Preallarme (entro 24 ore) | referente | se significativo: preallarme al CSIRT Italia, indicando se si sospetta un atto illecito o un impatto transfrontaliero; annota data e riferimento |
| Contenimento | tecnico | blocca indirizzi, revoca utenti o monitor, cambia chiavi dei ricevitori, attiva il nodo di riserva; stato *Contenuto* |
| Notifica (entro 72 ore) | referente | aggiorna la valutazione iniziale: gravità, impatto, indicatori di compromissione |
| Relazione finale (entro un mese) | responsabile sicurezza | descrizione, causa, misure adottate; stato *Chiuso* |
| Miglioramento | direzione | riesame, aggiornamento dell'analisi dei rischi |

### 5.3 Backup e continuità

- Backup automatico ogni giorno, ne restano 14 (si cambia in *Centrale e notifiche*).
- Ogni settimana: scaricare l'ultimo backup su un supporto fuori dal server (ufficio, archivio cifrato).
- Ogni anno: provare il ripristino su un server di prova (*Carica un backup → Ripristina*) e registrarlo come misura
  «Piano di continuità».
- Ricevitore di backup su un altro server o provider e, se il servizio è essenziale, nodo di riserva in un'altra sede.
- Le centrali d'allarme vanno impostate con **due ricevitori**: principale e backup.

---

## 6. Impostazioni consigliate

| Impostazione | Valore |
|:--|:--|
| Doppia verifica obbligatoria per chi amministra | attiva (di serie) |
| Gruppi con doppia verifica obbligatoria | anche Capiturno e Operatori se lavorano da fuori sede |
| Lunghezza minima della password | 12 o più |
| Chiusura per inattività | 120 minuti in sala, 30 per chi entra da telefono |
| Disattiva gli utenti inattivi | 90 giorni |
| Conservazione del registro attività | 730 giorni |
| Avviso nella pagina di accesso | «Accesso riservato al personale autorizzato. Le attività sono registrate.» |
| Centrali non ancora registrate | rifiutate, una volta registrati tutti gli impianti |
| Cifratura AES | su tutte le centrali che la supportano |
| HTTPS | sempre, con dominio e Caddy (`install.sh --domain`) |

---

<sub>Questo documento è una guida tecnica e non sostituisce la consulenza legale o di un auditor. I riferimenti
normativi vanno verificati sui testi ufficiali in vigore.</sub>
