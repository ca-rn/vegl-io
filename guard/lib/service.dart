// Servizio del turno (Android e iPhone): parte quando la guardia tocca «Inizia servizio» e si ferma a
// «Fine servizio». Finché è attivo, anche con l'app chiusa e lo schermo spento:
//  - prende la posizione ogni N secondi (N lo decide la centrale, più spesso durante un intervento)
//    e la manda subito: la sala la vede in tempo reale; senza rete resta in coda e parte dopo;
//  - resta collegato in tempo reale: fa suonare i nuovi interventi finché non si accettano e i
//    messaggi della sala; manda messaggi e foto della guardia.
// Non riparte da solo dopo un riavvio del telefono: la guardia riapre l'app e lo riprende.
import 'dart:async';
import 'dart:io' show Platform;

import 'package:battery_plus/battery_plus.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';
import 'package:geolocator/geolocator.dart';
import 'package:veglio_core/api.dart';
import 'package:veglio_core/live.dart';

import 'core/outbox.dart';
import 'core/queue.dart';
import 'core/sender.dart';
import 'core/view.dart';
import 'db.dart';
import 'notify.dart';
import 'photos.dart';
import 'session.dart';

/// Messaggi dall'app al servizio.
const msgFlush = 'manda';
const msgRefresh = 'aggiorna';
const msgReload = 'ricarica';
const msgEnd = 'fine';

/// Messaggio dal servizio all'app: lo stato salvato è cambiato.
const msgState = 'stato';

/// Ogni quanto ripetere un intervento non ancora accettato.
const jobRepeat = Duration(minutes: 2);

class ShiftService {
  static void init() {
    FlutterForegroundTask.init(
      androidNotificationOptions: AndroidNotificationOptions(
        channelId: 'turno',
        channelName: 'Servizio in corso',
        channelDescription: 'Notifica fissa durante il servizio: posizione e azioni mandate alla centrale',
        channelImportance: NotificationChannelImportance.LOW,
        priority: NotificationPriority.LOW,
        onlyAlertOnce: true,
      ),
      iosNotificationOptions: const IOSNotificationOptions(showNotification: false, playSound: false),
      foregroundTaskOptions: ForegroundTaskOptions(
        eventAction: ForegroundTaskEventAction.repeat(15000),
        // mai da solo: un servizio di posizione avviato senza la guardia Android lo blocca
        autoRunOnBoot: false,
        autoRunOnMyPackageReplaced: false,
        allowWakeLock: true,
        allowWifiLock: true,
      ),
    );
  }

  static Future<bool> get running => FlutterForegroundTask.isRunningService;

  /// Avvia il servizio (o lo ricarica se già attivo). Restituisce un errore leggibile, o null.
  static Future<String?> start() async {
    if (await running) {
      FlutterForegroundTask.sendDataToTask(msgReload);
      return null;
    }
    final r = await FlutterForegroundTask.startService(
      serviceId: 410,
      serviceTypes: [ForegroundServiceTypes.location],
      notificationTitle: 'In servizio',
      notificationText: 'Avvio della posizione…',
      callback: shiftCallback,
    );
    if (r is ServiceRequestFailure) return 'Il servizio non è partito: ${r.error}';
    return null;
  }

  static void send(String msg) => FlutterForegroundTask.sendDataToTask(msg);
}

@pragma('vm:entry-point')
void shiftCallback() {
  FlutterForegroundTask.setTaskHandler(ShiftTask());
}

class ShiftTask extends TaskHandler {
  Saved? _saved;
  Api? _api;
  SqlQueue? _q;
  LiveLink? _link;
  StreamSubscription<Position>? _gps;
  final _battery = Battery();
  int _every = 10;
  DateTime? _lastFix;
  DateTime? _lastSent;
  DateTime _lastRefresh = DateTime.fromMillisecondsSinceEpoch(0);
  bool _busy = false;
  bool _outBusy = false;
  bool _again = false;
  bool _ending = false;
  bool _warnedLogin = false;
  String _gpsProblem = '';
  FlushReport? _last;
  final _notified = <int, DateTime>{};

  @override
  Future<void> onStart(DateTime timestamp, TaskStarter starter) async {
    WidgetsFlutterBinding.ensureInitialized();
    try {
      await Notify.instance.init();
    } catch (e) {
      debugPrint('notifiche non disponibili: $e');
    }
    await _setup();
  }

  Future<void> _setup() async {
    await _link?.stop();
    _link = null;
    _saved = await SessionStore.load();
    final saved = _saved;
    if (saved == null) {
      _show('Apri l\'app e accedi per iniziare il servizio');
      return;
    }
    _q = SqlQueue(await openDb(), saved.scope);
    _api = saved.api();
    final state = await _q!.lastState();
    _every = gpsSeconds(state);
    await _startGps();
    if (saved.cookie != null) {
      _link = LiveLink(_api!, onMessage: _onLive, onState: _onLink)..start();
    }
    await _tick(refresh: true);
  }

  /// [manager]: GPS letto direttamente da Android invece che dai servizi Google. Serve quando la
  /// «precisione della posizione Google» è spenta: senza app aperta i servizi Google non possono
  /// chiedere di accenderla e danno errore.
  Future<void> _startGps({bool manager = false}) async {
    await _gps?.cancel();
    _gps = null;
    if (_ending) return;
    final perm = await Geolocator.checkPermission();
    if (perm != LocationPermission.whileInUse && perm != LocationPermission.always) {
      _gpsProblem = 'Posizione non permessa: apri l\'app';
      return;
    }
    _gpsProblem = '';
    _gps = Geolocator.getPositionStream(
      locationSettings: Platform.isIOS
          ? AppleSettings(
              accuracy: LocationAccuracy.high,
              distanceFilter: 0,
              activityType: ActivityType.otherNavigation,
              // iOS tiene viva l'app finché arrivano posizioni: non le deve sospendere da solo
              pauseLocationUpdatesAutomatically: false,
              allowBackgroundLocationUpdates: true,
              showBackgroundLocationIndicator: true,
            )
          : AndroidSettings(
              accuracy: LocationAccuracy.high,
              distanceFilter: 0,
              intervalDuration: Duration(seconds: _every),
              forceLocationManager: manager,
            ),
    ).listen(_onFix, onError: (Object e) {
      if (!manager && Platform.isAndroid) {
        debugPrint('GPS con i servizi Google non disponibile ($e): uso quello di Android');
        _startGps(manager: true);
        return;
      }
      _gpsProblem = e is LocationServiceDisabledException ? 'Posizione del telefono spenta: riattivala' : 'GPS: $e';
      _status();
    });
  }

  Future<void> _onFix(Position p) async {
    final now = DateTime.now();
    // al massimo una posizione ogni N secondi, anche se il GPS ne manda di più
    if (_lastFix != null && now.difference(_lastFix!) < Duration(seconds: _every - 2)) return;
    _lastFix = now;
    _gpsProblem = '';
    int? battery;
    try {
      battery = await _battery.batteryLevel;
    } catch (_) {
      battery = null;
    }
    await _q?.addPosition(Pos(
      at: nowIso(p.timestamp),
      lat: p.latitude,
      lon: p.longitude,
      acc: p.accuracy,
      speed: p.speed >= 0 ? p.speed : null,
      battery: battery != null && battery >= 0 && battery <= 100 ? battery : null,
    ));
    // subito alla centrale, senza aspettare il giro dei 15 secondi
    unawaited(_tick());
  }

  void _onLive(Map<String, dynamic> m) {
    switch (m['type']) {
      // un intervento nuovo o cambiato per questa guardia (la centrale lo manda solo a lei)
      case 'assignment':
        unawaited(_tick(refresh: true));
      // un messaggio della chat (anche quelli scritti da lei, che arrivano a conferma)
      case 'guard_chat':
        final msg = m['message'];
        if (msg is Map && msg['from_guard'] != true) {
          final text = '${msg['text'] ?? ''}'.trim();
          unawaited(Notify.instance.chat('${msg['author'] ?? ''}', text.isEmpty ? 'Foto' : text));
        }
        unawaited(_tick(refresh: true));
      // la centrale ha inviato, cambiato o tolto dei turni di questa guardia
      case 'guard_rota':
        unawaited(Notify.instance.rota());
        unawaited(_tick(refresh: true));
    }
  }

  /// Messaggi e foto per la sala: vanno per conto loro, così una foto lenta non ferma la posizione.
  Future<void> _flushOut() async {
    final api = _api, q = _q;
    if (_outBusy || api == null || q == null || api.cookie == null) return;
    _outBusy = true;
    try {
      final rep = await flushOutbox(api, q, read: readPhoto, delete: deletePhoto);
      if (rep.sent > 0 || rep.rejected > 0) FlutterForegroundTask.sendDataToMain(msgState);
    } catch (e) {
      debugPrint('messaggi non mandati: $e');
    } finally {
      _outBusy = false;
    }
  }

  void _onLink(LinkState s, String detail) {
    if (s == LinkState.online) unawaited(_tick(refresh: true));
    if (s == LinkState.ended) unawaited(_needLogin(detail));
  }

  Future<void> _needLogin(String detail) async {
    if (_warnedLogin) return;
    _warnedLogin = true;
    await Notify.instance.problem('Accedi di nuovo a Vegl-IO Guardie',
        '$detail. La posizione e le azioni restano sul telefono e partono appena accedi.');
  }

  Future<void> _tick({bool refresh = false}) async {
    if (_busy) {
      _again = true;
      return;
    }
    _busy = true;
    try {
      final api = _api, q = _q;
      if (api == null || q == null) return;
      unawaited(_flushOut());
      if (api.cookie != null) {
        final rep = await flushQueue(api, q);
        _last = rep;
        if (rep.positions > 0) _lastSent = DateTime.now();
        if (rep.state == FlushState.needLogin) await _needLogin(rep.message);
        if (rep.state == FlushState.done && _warnedLogin) {
          _warnedLogin = false;
          await Notify.instance.clearProblem();
        }
        if (rep.sent > 0 || rep.rejected > 0) refresh = true;
        if (rep.state == FlushState.done &&
            (refresh || DateTime.now().difference(_lastRefresh) > const Duration(seconds: 60))) {
          await _refresh(api, q);
        }
      }
      await _jobsAlert(q);
      if (_ending && (await q.waiting()).isEmpty) {
        await Notify.instance.clearProblem();
        await FlutterForegroundTask.stopService();
        return;
      }
      await _status();
    } catch (e) {
      debugPrint('servizio: $e');
    } finally {
      _busy = false;
      if (_again) {
        _again = false;
        unawaited(_tick(refresh: true));
      }
    }
  }

  Future<void> _refresh(Api api, SqlQueue q) async {
    try {
      final s = await api.send('GET', '/api/guard/state');
      if (s is! Map) return;
      final state = s.cast<String, dynamic>();
      await q.saveState(state);
      _lastRefresh = DateTime.now();
      FlutterForegroundTask.sendDataToMain(msgState);
      final every = gpsSeconds(state);
      if (every != _every) {
        _every = every;
        await _startGps();
      }
      // servizio chiuso dalla centrale (e non c'è un inizio servizio ancora in coda): ci si ferma
      final waiting = await q.waiting();
      if (state['shift'] == null && !waiting.any((a) => a.kind == 'shift_start') && !_ending) {
        _ending = true;
        await _gps?.cancel();
        _gps = null;
      }
    } catch (e) {
      debugPrint('stato non letto: $e');
    }
  }

  /// Interventi da accettare: suonano subito e poi ogni [jobRepeat]; si tolgono quando accettati.
  Future<void> _jobsAlert(SqlQueue q) async {
    final state = await q.lastState();
    if (state == null) return;
    final view = GuardView.build(state, await q.waiting());
    final open = {for (final j in view.openJobs.where((j) => j.acceptedAt == null)) j.id: j};
    for (final id in _notified.keys.toList()) {
      if (!open.containsKey(id)) {
        _notified.remove(id);
        await Notify.instance.cancel(id);
      }
    }
    final now = DateTime.now();
    for (final j in open.values) {
      final last = _notified[j.id];
      if (last == null || now.difference(last) >= jobRepeat) {
        _notified[j.id] = now;
        await Notify.instance.job(j);
      }
    }
  }

  Future<void> _status() async {
    final q = _q;
    if (q == null) return;
    final waiting = (await q.waiting()).length;
    final pos = await q.positionCount();
    String text;
    if (_ending) {
      text = 'Fine servizio registrata: la mando alla centrale appena c\'è rete';
    } else if (_gpsProblem.isNotEmpty) {
      text = _gpsProblem;
    } else if (_api?.cookie == null || _last?.state == FlushState.needLogin) {
      text = 'Accedi di nuovo dall\'app: posizione e azioni restano sul telefono';
    } else if (waiting > 0 || pos > 1) {
      final parts = [if (waiting > 0) '$waiting azioni', if (pos > 1) '$pos posizioni'];
      text = 'Senza rete: ${parts.join(' e ')} da mandare';
    } else if (_lastSent != null) {
      final t = _lastSent!;
      text = 'Posizione mandata alle ${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
    } else {
      text = 'Ricerca della posizione…';
    }
    _show(text);
  }

  void _show(String text) {
    FlutterForegroundTask.updateService(notificationTitle: 'In servizio', notificationText: text);
  }

  @override
  void onRepeatEvent(DateTime timestamp) => unawaited(_tick());

  @override
  void onReceiveData(Object data) {
    switch (data) {
      case msgFlush:
        unawaited(_tick());
      case msgRefresh:
        unawaited(_tick(refresh: true));
      case msgReload:
        _ending = false;
        _warnedLogin = false;
        unawaited(_setup());
      case msgEnd:
        _ending = true;
        unawaited(_gps?.cancel());
        _gps = null;
        unawaited(_tick(refresh: true));
    }
  }

  @override
  void onNotificationPressed() {
    FlutterForegroundTask.launchApp('/');
  }

  @override
  Future<void> onDestroy(DateTime timestamp, bool isTimeout) async {
    await _gps?.cancel();
    await _link?.stop();
  }
}
