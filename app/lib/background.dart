// Android: servizio sempre attivo che tiene il collegamento con la centrale anche
// con l'app chiusa e lo schermo spento. La notifica fissa dice sempre lo stato vero.
import 'dart:async';
import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';

import 'alerts.dart';
import 'api.dart';
import 'live.dart';
import 'session.dart';

/// Dopo quanto tempo senza collegamento avvisare in modo evidente.
const offlineAlarmAfter = Duration(minutes: 3);

class AndroidService {
  static bool get supported => Platform.isAndroid;

  static void init() {
    if (!supported) return;
    FlutterForegroundTask.init(
      androidNotificationOptions: AndroidNotificationOptions(
        channelId: 'servizio',
        channelName: 'Vegl-IO in ascolto',
        channelDescription: 'Notifica fissa: mostra se l\'app sta ricevendo gli allarmi',
        channelImportance: NotificationChannelImportance.LOW,
        priority: NotificationPriority.LOW,
        onlyAlertOnce: true,
      ),
      iosNotificationOptions: const IOSNotificationOptions(showNotification: false, playSound: false),
      foregroundTaskOptions: ForegroundTaskOptions(
        eventAction: ForegroundTaskEventAction.repeat(60000),
        autoRunOnBoot: true,
        autoRunOnMyPackageReplaced: true,
        allowWakeLock: true,
        allowWifiLock: true,
      ),
    );
  }

  /// Permessi necessari: notifiche e niente risparmio energetico (altrimenti Android
  /// toglie la rete al servizio quando il telefono è fermo).
  static Future<void> askPermissions() async {
    if (!supported) return;
    if (await FlutterForegroundTask.checkNotificationPermission() != NotificationPermission.granted) {
      await FlutterForegroundTask.requestNotificationPermission();
    }
    if (!await FlutterForegroundTask.isIgnoringBatteryOptimizations) {
      await FlutterForegroundTask.requestIgnoreBatteryOptimization();
    }
  }

  static Future<bool> get batteryOk async => !supported || await FlutterForegroundTask.isIgnoringBatteryOptimizations;

  static Future<void> start() async {
    if (!supported) return;
    if (await FlutterForegroundTask.isRunningService) {
      FlutterForegroundTask.sendDataToTask('ricarica');
      return;
    }
    await FlutterForegroundTask.startService(
      serviceId: 409,
      serviceTypes: [ForegroundServiceTypes.remoteMessaging],
      notificationTitle: 'Vegl-IO',
      notificationText: 'Collegamento alla centrale…',
      callback: startCallback,
    );
  }

  static Future<void> stop() async {
    if (supported && await FlutterForegroundTask.isRunningService) {
      await FlutterForegroundTask.stopService();
    }
  }
}

@pragma('vm:entry-point')
void startCallback() {
  FlutterForegroundTask.setTaskHandler(ListenTask());
}

class ListenTask extends TaskHandler {
  LiveLink? _link;
  AlarmWatch? _watch;
  bool _warnedOffline = false;
  String _host = '';

  @override
  Future<void> onStart(DateTime timestamp, TaskStarter starter) async {
    WidgetsFlutterBinding.ensureInitialized();
    await Alerts.instance.init();
    _watch = AlarmWatch(Alerts.instance);
    await _connect();
  }

  Future<void> _connect() async {
    await _link?.stop();
    _link = null;
    final saved = await SessionStore.load();
    if (saved == null || saved.cookie == null) {
      _show('Non in ascolto: apri Vegl-IO e accedi');
      return;
    }
    _host = saved.server.host;
    final api = SessionStore.apiFor(saved);
    _link = LiveLink(
      api,
      onMessage: (m) => _watch?.handle(m),
      onCatchUp: (p) async => _watch?.catchUp(p),
      onState: _onState,
    )..start();
  }

  void _onState(LinkState s, String detail) {
    switch (s) {
      case LinkState.connecting:
        _show('Collegamento a $_host…');
      case LinkState.online:
        _show('In ascolto · $_host');
        if (_warnedOffline) {
          _warnedOffline = false;
          Alerts.instance.clearProblem();
        }
      case LinkState.offline:
        _show('Collegamento perso, riprovo… ($detail)');
      case LinkState.ended:
        _show('NON in ascolto: sessione terminata, accedi di nuovo');
        SessionStore.forgetCookie();
        Alerts.instance.problem('Vegl-IO non riceve più gli allarmi', '$detail. Apri l\'app e accedi di nuovo.');
    }
  }

  void _show(String text) {
    FlutterForegroundTask.updateService(notificationTitle: 'Vegl-IO', notificationText: text);
  }

  @override
  void onRepeatEvent(DateTime timestamp) {
    final since = _link?.offlineSince;
    if (since != null && !_warnedOffline && DateTime.now().difference(since) >= offlineAlarmAfter) {
      _warnedOffline = true;
      Alerts.instance.problem('Vegl-IO non riceve gli allarmi',
          'Nessun collegamento con la centrale da ${DateTime.now().difference(since).inMinutes} minuti');
    }
  }

  @override
  void onReceiveData(Object data) {
    if (data == 'ricarica') unawaited(_connect());
    if (data == 'riprova') _link?.retryNow();
  }

  @override
  void onNotificationPressed() {
    FlutterForegroundTask.launchApp('/');
  }

  @override
  Future<void> onDestroy(DateTime timestamp, bool isTimeout) async {
    await _link?.stop();
  }
}

/// Usato anche fuori da Android per sapere se un errore è una sessione finita.
bool isSessionEnd(Object e) => e is SessionEnded;
