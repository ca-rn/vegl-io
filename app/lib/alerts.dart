// Avvisi del sistema operativo: allarmi (forti, con suono) e problemi di collegamento.
// Funziona sia nell'app sia nel servizio Android in background.
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'models.dart';

const _alarmChannel = 'allarmi';
const _linkChannel = 'collegamento';
const problemId = 900000001;

class Alerts {
  Alerts._();
  static final Alerts instance = Alerts._();

  final _plugin = FlutterLocalNotificationsPlugin();
  bool _ready = false;
  void Function(int eventId)? onOpen;

  Future<void> init() async {
    if (_ready) return;
    const android = AndroidInitializationSettings('@mipmap/ic_launcher');
    const darwin = DarwinInitializationSettings(
        requestAlertPermission: false, requestBadgePermission: false, requestSoundPermission: false);
    const windows = WindowsInitializationSettings(
        appName: 'Vegl-IO', appUserModelId: 'CARN.VeglIO.App', guid: '5b0d6a3e-7c41-4c8e-9f2a-3e6d1b9c4a70');
    const linux = LinuxInitializationSettings(defaultActionName: 'Apri');
    await _plugin.initialize(
      settings: const InitializationSettings(
          android: android, iOS: darwin, macOS: darwin, windows: windows, linux: linux),
      onDidReceiveNotificationResponse: (r) {
        final id = int.tryParse(r.payload ?? '');
        if (id != null) onOpen?.call(id);
      },
    );
    final a = _plugin.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();
    await a?.createNotificationChannel(const AndroidNotificationChannel(
      _alarmChannel,
      'Allarmi',
      description: 'Allarmi da gestire: suonano anche con il telefono in silenzioso se lo consenti',
      importance: Importance.max,
      playSound: true,
      enableVibration: true,
      audioAttributesUsage: AudioAttributesUsage.alarm,
    ));
    await a?.createNotificationChannel(const AndroidNotificationChannel(
      _linkChannel,
      'Collegamento con la centrale',
      description: 'Avvisa quando l\'app non riceve più gli allarmi',
      importance: Importance.high,
    ));
    _ready = true;
  }

  /// Se l'app è stata aperta toccando una notifica di allarme, restituisce l'evento.
  Future<int?> launchEventId() async {
    try {
      final d = await _plugin.getNotificationAppLaunchDetails();
      if (d != null && d.didNotificationLaunchApp) return int.tryParse(d.notificationResponse?.payload ?? '');
    } catch (e) {
      debugPrint('apertura da notifica non leggibile: $e');
    }
    return null;
  }

  /// Chiede il permesso di mostrare le notifiche (Android 13+, iPhone, Mac).
  Future<void> askPermission() async {
    if (Platform.isAndroid) {
      await _plugin.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
          ?.requestNotificationsPermission();
    } else if (Platform.isIOS) {
      await _plugin.resolvePlatformSpecificImplementation<IOSFlutterLocalNotificationsPlugin>()
          ?.requestPermissions(alert: true, badge: true, sound: true);
    } else if (Platform.isMacOS) {
      await _plugin.resolvePlatformSpecificImplementation<MacOSFlutterLocalNotificationsPlugin>()
          ?.requestPermissions(alert: true, badge: true, sound: true);
    }
  }

  NotificationDetails _details(String channel, {bool loud = false}) => NotificationDetails(
        android: AndroidNotificationDetails(
          channel,
          channel == _alarmChannel ? 'Allarmi' : 'Collegamento con la centrale',
          importance: loud ? Importance.max : Importance.high,
          priority: loud ? Priority.max : Priority.high,
          category: loud ? AndroidNotificationCategory.alarm : AndroidNotificationCategory.error,
          fullScreenIntent: loud,
          audioAttributesUsage: loud ? AudioAttributesUsage.alarm : AudioAttributesUsage.notification,
          ticker: 'Vegl-IO',
        ),
        iOS: const DarwinNotificationDetails(presentAlert: true, presentSound: true, presentBanner: true),
        macOS: const DarwinNotificationDetails(presentAlert: true, presentSound: true, presentBanner: true),
        windows: const WindowsNotificationDetails(),
      );

  Future<void> alarm(AlarmEvent e) async {
    final where = e.whereText;
    await _plugin.show(
      id: e.id & 0x3fffffff,
      title: '${e.categoryText} · ${e.site}',
      body: [e.description, if (where.isNotEmpty) where].join('\n'),
      notificationDetails: _details(_alarmChannel, loud: true),
      payload: '${e.id}',
    );
  }

  Future<void> summary(int count) => _plugin.show(
        id: problemId - 1,
        title: '$count allarmi da gestire',
        body: 'Apri Vegl-IO per vederli',
        notificationDetails: _details(_alarmChannel, loud: true),
      );

  Future<void> cancelEvent(int id) => _plugin.cancel(id: id & 0x3fffffff);

  Future<void> problem(String title, String body) => _plugin.show(
        id: problemId,
        title: title,
        body: body,
        notificationDetails: _details(_linkChannel),
      );

  Future<void> clearProblem() => _plugin.cancel(id: problemId);
}

/// Decide quali allarmi far suonare: solo quelli da gestire e mai due volte lo stesso,
/// anche dopo un riavvio (gli id già avvisati restano salvati).
class AlarmWatch {
  AlarmWatch(this.alerts);
  final Alerts alerts;
  static const _key = 'avvisati';
  final Set<int> _seen = {};
  bool _loaded = false;

  Future<void> _load() async {
    if (_loaded) return;
    final p = await SharedPreferences.getInstance();
    _seen.addAll((p.getStringList(_key) ?? const []).map(int.tryParse).whereType<int>());
    _loaded = true;
  }

  Future<void> _save() async {
    final p = await SharedPreferences.getInstance();
    final list = _seen.toList()..sort();
    await p.setStringList(_key, list.skip(max0(list.length - 1000)).map((e) => '$e').toList());
  }

  static int max0(int n) => n < 0 ? 0 : n;

  Future<void> catchUp(List<AlarmEvent> pending) async {
    await _load();
    final fresh = pending.where((e) => e.pending && !_seen.contains(e.id)).toList();
    if (fresh.isEmpty) return;
    _seen.addAll(fresh.map((e) => e.id));
    await _save();
    if (fresh.length > 3) {
      await alerts.summary(fresh.length);
    } else {
      for (final e in fresh) {
        await alerts.alarm(e);
      }
    }
  }

  Future<void> handle(Map<String, dynamic> msg) async {
    try {
      if (msg['type'] == 'event' && msg['event'] is Map) {
        final e = AlarmEvent((msg['event'] as Map).cast<String, dynamic>());
        await _load();
        if (e.pending && _seen.add(e.id)) {
          await _save();
          await alerts.alarm(e);
        }
      } else if (msg['type'] == 'update' && msg['events'] is List) {
        for (final m in (msg['events'] as List).whereType<Map>()) {
          final e = AlarmEvent(m.cast<String, dynamic>());
          if (e.acked) await alerts.cancelEvent(e.id);
        }
      }
    } catch (e) {
      debugPrint('avviso non mostrato: $e');
    }
  }
}
