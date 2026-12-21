# Sicurezza

## Versioni supportate

Le correzioni di sicurezza escono nell'ultima versione pubblicata: aggiorna sempre a quella.

## Segnalare una vulnerabilità

Non aprire una issue pubblica. Usa **Security → Report a vulnerability** in questo repository
(segnalazione privata di GitHub), indicando:

- versione di Vegl-IO e modo di installazione (Docker, servizio, Windows)
- descrizione del problema e impatto (cosa può fare chi lo sfrutta)
- passi per riprodurlo, senza dati reali di clienti o impianti

Riceverai una prima risposta entro 5 giorni lavorativi. Quando la correzione è pubblicata la vulnerabilità viene
descritta nelle note di versione, citando chi l'ha segnalata se lo desidera.

## Per chi installa Vegl-IO

- aggiorna rilanciando `install.sh`: configurazione e dati restano
- tieni attiva la doppia verifica per gli amministratori e controlla *Gestione → Sicurezza → Conformità*
- pubblica la pagina solo in HTTPS e apri soltanto le porte che usi
- vedi [docs/CONFORMITA.md](docs/CONFORMITA.md) per NIS2 e ISO/IEC 27001
