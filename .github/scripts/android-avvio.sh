#!/usr/bin/env bash
# Installa l'APK di release sull'emulatore, lo avvia e controlla che resti aperto senza errori.
# Uso: android-avvio.sh FILE.apk [pacchetto]   (predefinito: l'app operatore)
set -u
APK="$1"
PKG="${2:-com.carn.veglio}"
adb wait-for-device
adb install -r -g "$APK" || exit 1
adb logcat -c
adb shell am start -W -n "$PKG/.MainActivity" || exit 1
sleep 30
adb logcat -d > logcat.txt
if grep -q "FATAL EXCEPTION" logcat.txt; then
  echo "L'app si è chiusa con un errore:"; grep -A30 "FATAL EXCEPTION" logcat.txt | head -60; exit 1
fi
if [ -z "$(adb shell pidof $PKG | tr -d '\r')" ]; then
  echo "L'app non è più in esecuzione"; grep -iE "$PKG|flutter" logcat.txt | tail -60; exit 1
fi
adb exec-out screencap -p > android-avvio.png
echo "App avviata e in esecuzione"
