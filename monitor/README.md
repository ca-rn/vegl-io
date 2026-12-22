# Vegl-IO Monitor (schermo da 7" con ESP32-S3)

Firmware per lo schermo **VIEWE UEDX80480070E-WB-A** (ESP32-S3 con 16 MB di memoria e 8 MB di PSRAM,
schermo 800×480, touch capacitivo). Lo schermo mostra il sinottico della centrale e, se lo attivi per
quel monitor, lo stato dei servizi e le guardie in servizio.

Il monitor **mostra e basta**: non può prendere in carico allarmi, inserire impianti o cambiare nulla.

## A che punto è

| Versione | Cosa fa |
|---|---|
| 0.1 (prova) | Prova lo schermo: barre di colore, quadratini negli angoli, lettere accentate, punto dove tocchi |
| 0.2 (in arrivo) | Wi-Fi, abbinamento con il link di Gestione → Monitor, sinottico, servizi, guardie |

## Dove prendere il firmware

Lo compila GitHub a ogni modifica: in **Actions → Monitor ESP32** apri l'ultima esecuzione verde e
scarica `Veglio-Monitor-ESP32`. Dentro ci sono:

- `veglio-monitor-completo.bin`: la prima volta, si scrive dall'indirizzo `0x0`;
- `veglio-monitor.bin`: per gli aggiornamenti, solo il programma all'indirizzo `0x20000` (Wi-Fi e
  abbinamento restano).

## Caricarlo sulla scheda

Serve [esptool](https://github.com/espressif/esptool/releases) (c'è anche già pronto per Windows,
senza installare Python). Collega la scheda con il cavo USB-C: su Windows compare come
"USB-SERIAL CH340" con un numero di porta (es. COM5).

Prima di tutto salva il firmware di fabbrica, così puoi sempre tornare indietro:

```
esptool --chip esp32s3 --port COM5 read-flash 0 0x1000000 fabbrica.bin
```

La prima volta:

```
esptool --chip esp32s3 --port COM5 --baud 921600 write-flash 0x0 veglio-monitor-completo.bin
```

Gli aggiornamenti:

```
esptool --chip esp32s3 --port COM5 --baud 921600 write-flash 0x20000 veglio-monitor.bin
```

Se la scrittura non parte, tieni premuto il tasto **BOOT**, premi e rilascia **RST**, poi rilascia BOOT.

## Abbinamento (dalla versione 0.2)

1. In Vegl-IO apri **Gestione → Monitor → Nuovo monitor** e copia il link (vale 15 minuti, una volta sola).
2. Alla prima accensione lo schermo crea una rete Wi-Fi sua e mostra un codice QR: inquadralo con il
   telefono, scegli la rete Wi-Fi del posto, scrivi la sua password e incolla il link.
3. Lo schermo si collega alla centrale e resta abbinato finché non lo revochi da Gestione → Monitor.

La chiave del monitor resta nella memoria della scheda: non compare mai sullo schermo né nei messaggi
sulla porta seriale. Se perdi lo schermo, revocalo da Gestione → Monitor.

## Servizi e guardie

Di serie il monitor vede solo gli impianti. In **Gestione → Monitor** puoi attivare, per ogni schermo:

- **Mostra servizi**: ricevitori, nodo di riserva, ultima copia del database, operatori collegati;
- **Mostra guardie**: nomi, posizione e intervento in corso delle guardie in servizio. Lo può attivare
  solo chi gestisce le guardie e segue tutti gli impianti. Metti lo schermo dove lo vede solo chi
  deve: le posizioni dei dipendenti sono dati personali.

## Compilarlo da soli

Serve ESP-IDF 5.4 e Node.js (per creare i caratteri con le lettere accentate):

```
bash tools/genera_caratteri.sh
idf.py build
```

Caratteri: Atkinson Hyperlegible (SIL Open Font License 1.1) e simboli FontAwesome 5 dal repository
di LVGL. Librerie: LVGL 9.2, esp_lvgl_port, driver GT911 di Espressif.
