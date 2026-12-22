#!/usr/bin/env bash
# Crea il progetto iPhone dell'app guardie (guard/ios) sul Mac di GitHub: non è nel repository,
# si rigenera a ogni compilazione con le stesse impostazioni.
#  - identificativo com.carn.veglio.guardie, nome «Vegl-IO Guardie», iOS 15.5 o più recente
#  - posizione anche con l'app in sottofondo (solo durante il servizio), fotocamera per foto e QR
#  - servizio del turno (flutter_foreground_task) con i plugin registrati anche nel suo motore
set -euo pipefail
cd "$(dirname "$0")/../../guard"

if [ ! -d ios ]; then
  flutter create --platforms=ios --org com.carn.veglio --project-name veglio_guardie . >/dev/null
fi

PBX=ios/Runner.xcodeproj/project.pbxproj
sed -i '' -E 's/PRODUCT_BUNDLE_IDENTIFIER = com\.carn\.veglio\.veglioGuardie;/PRODUCT_BUNDLE_IDENTIFIER = com.carn.veglio.guardie;/' "$PBX"
sed -i '' -E 's/PRODUCT_BUNDLE_IDENTIFIER = com\.carn\.veglio\.veglioGuardie\.RunnerTests;/PRODUCT_BUNDLE_IDENTIFIER = com.carn.veglio.guardie.RunnerTests;/' "$PBX"
sed -i '' -E 's/IPHONEOS_DEPLOYMENT_TARGET = [0-9.]+;/IPHONEOS_DEPLOYMENT_TARGET = 15.5;/' "$PBX"
grep -q "PRODUCT_BUNDLE_IDENTIFIER = com.carn.veglio.guardie;" "$PBX"

# Podfile: versione minima di iOS (la fotocamera per i QR la richiede)
if [ -f ios/Podfile ]; then
  sed -i '' -E "s/^# ?platform :ios, '[0-9.]+'/platform :ios, '15.5'/" ios/Podfile
fi

P=ios/Runner/Info.plist
pb() { /usr/libexec/PlistBuddy -c "$1" "$P" >/dev/null 2>&1 || true; }
set_str() { plutil -replace "$1" -string "$2" "$P"; }   # plutil: gli apostrofi nel testo non rompono il comando
set_str CFBundleDisplayName "Vegl-IO Guardie"
set_str NSLocationWhenInUseUsageDescription "Durante il servizio la posizione va alla centrale operativa, che vede dove sei e ti manda all'intervento più vicino."
set_str NSLocationAlwaysAndWhenInUseUsageDescription "Durante il servizio la posizione continua ad andare alla centrale anche con lo schermo spento o con un'altra app aperta. Fuori servizio non viene usata."
set_str NSCameraUsageDescription "La fotocamera serve per le foto dal posto mandate alla centrale e per leggere i QR dei punti di ronda e dell'abbinamento."
set_str NSPhotoLibraryUsageDescription "Per mandare alla centrale una foto già scattata."
pb "Delete :UIBackgroundModes"
/usr/libexec/PlistBuddy -c "Add :UIBackgroundModes array" "$P"
/usr/libexec/PlistBuddy -c "Add :UIBackgroundModes:0 string location" "$P"
/usr/libexec/PlistBuddy -c "Add :UIBackgroundModes:1 string fetch" "$P"
pb "Delete :BGTaskSchedulerPermittedIdentifiers"
/usr/libexec/PlistBuddy -c "Add :BGTaskSchedulerPermittedIdentifiers array" "$P"
/usr/libexec/PlistBuddy -c "Add :BGTaskSchedulerPermittedIdentifiers:0 string com.pravera.flutter_foreground_task.refresh" "$P"
pb "Delete :ITSAppUsesNonExemptEncryption"
/usr/libexec/PlistBuddy -c "Add :ITSAppUsesNonExemptEncryption bool false" "$P"     # solo HTTPS standard

# AppDelegate: i plugin (posizione, notifiche, archivio) servono anche al servizio del turno
cat > ios/Runner/AppDelegate.swift <<'SWIFT'
import Flutter
import UIKit
import flutter_foreground_task

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    // il servizio del turno gira in un suo motore Flutter: anche lì servono posizione, notifiche, archivio
    SwiftFlutterForegroundTaskPlugin.setPluginRegistrantCallback { registry in
      GeneratedPluginRegistrant.register(with: registry)
    }
    UNUserNotificationCenter.current().delegate = self as UNUserNotificationCenterDelegate
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
  }
}
SWIFT
grep -q "FlutterImplicitEngineDelegate" ios/Runner/SceneDelegate.swift ios/Runner/AppDelegate.swift

# icona: quella ambra dell'app Android, 1024x1024 senza trasparenza (Apple la rifiuta)
ICON=ios/Runner/Assets.xcassets/AppIcon.appiconset
rm -f "$ICON"/*.png
sips -s format jpeg assets/icon.png --out /tmp/icona.jpg >/dev/null
sips -s format png -z 1024 1024 /tmp/icona.jpg --out "$ICON/icona-1024.png" >/dev/null
cat > "$ICON/Contents.json" <<'JSON'
{
  "images" : [ { "filename" : "icona-1024.png", "idiom" : "universal", "platform" : "ios", "size" : "1024x1024" } ],
  "info" : { "author" : "xcode", "version" : 1 }
}
JSON
echo "Progetto iPhone dell'app guardie pronto"
