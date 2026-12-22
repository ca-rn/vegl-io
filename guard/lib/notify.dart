// Notifiche: nuovi interventi (forti, ripetute finché non si accettano) e problemi del servizio.
// Funziona sia nell'app sia nel servizio del turno.
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'core/view.dart';

const _jobChannel = 'interventi';
const _problemChannel = 'servizio_problemi';
const problemId = 900000002;

class Notify {
  Notify._();
  static final Notify instance = Notify._();

  final _plugin = FlutterLocalNotificationsPlugin();
  bool _ready = false;
  void Function(int jobId)? onOpen;

  Future<void> init() async {
    if (_ready) return;
    await _plugin.initialize(
      settings: const InitializationSettings(android: AndroidInitializationSettings('@mipmap/ic_launcher')),
      onDidReceiveNotificationResponse: (r) {
        final id = int.tryParse(r.payload ?? '');
        if (id != null) onOpen?.call(id);
      },
    );
    final a = _plugin.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();
    await a?.createNotificationChannel(const AndroidNotificationChannel(
      _jobChannel,
      'Interventi',
      description: 'Interventi mandati dalla centrale: suonano finché non li accetti',
      importance: Importance.max,
      playSound: true,
      enableVibration: true,
      audioAttributesUsage: AudioAttributesUsage.alarm,
    ));
    await a?.createNotificationChannel(const AndroidNotificationChannel(
      _problemChannel,
      'Problemi del servizio',
      description: 'Avvisa quando la posizione o le azioni non arrivano alla centrale',
      importance: Importance.high,
    ));
    _ready = true;
  }

  Future<void> askPermission() async {
    await _plugin
        .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
        ?.requestNotificationsPermission();
  }

  Future<int?> launchJobId() async {
    try {
      final d = await _plugin.getNotificationAppLaunchDetails();
      if (d != null && d.didNotificationLaunchApp) return int.tryParse(d.notificationResponse?.payload ?? '');
    } catch (e) {
      debugPrint('apertura da notifica non leggibile: $e');
    }
    return null;
  }

  Future<void> job(Job j) async {
    await init();
    await _plugin.show(
      id: j.id,
      title: 'Intervento: ${j.placeName}',
      body: [j.what, j.address].where((x) => x.isNotEmpty).join(' · '),
      notificationDetails: const NotificationDetails(
        android: AndroidNotificationDetails(
          _jobChannel,
          'Interventi',
          importance: Importance.max,
          priority: Priority.max,
          category: AndroidNotificationCategory.alarm,
          fullScreenIntent: false,
          ticker: 'Nuovo intervento',
        ),
      ),
      payload: '${j.id}',
    );
  }

  Future<void> cancel(int id) async {
    try {
      await _plugin.cancel(id: id);
    } catch (e) {
      debugPrint('notifica non tolta: $e');
    }
  }

  Future<void> problem(String title, String body) async {
    await init();
    await _plugin.show(
      id: problemId,
      title: title,
      body: body,
      notificationDetails: const NotificationDetails(
        android: AndroidNotificationDetails(_problemChannel, 'Problemi del servizio',
            importance: Importance.high, priority: Priority.high),
      ),
    );
  }

  Future<void> clearProblem() => cancel(problemId);
}
