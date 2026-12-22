// Notifiche: nuovi interventi (forti, ripetute finché non si accettano), messaggi della sala e
// problemi del servizio.
// Funziona sia nell'app sia nel servizio del turno.
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'core/view.dart';

const _jobChannel = 'interventi';
const _problemChannel = 'servizio_problemi';
const _chatChannel = 'chat';
const chatId = 900000003;
const chatPayload = 'chat';
const problemId = 900000002;
const rotaId = 900000004;
const rotaPayload = 'turni';

class Notify {
  Notify._();
  static final Notify instance = Notify._();

  final _plugin = FlutterLocalNotificationsPlugin();
  bool _ready = false;
  /// Notifica toccata: il numero di un intervento, o [chatPayload].
  void Function(String payload)? onOpen;

  Future<void> init() async {
    if (_ready) return;
    await _plugin.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@mipmap/ic_launcher'),
        // su iPhone il permesso si chiede a «Inizia servizio», non all'apertura
        iOS: DarwinInitializationSettings(
            requestAlertPermission: false, requestBadgePermission: false, requestSoundPermission: false),
      ),
      onDidReceiveNotificationResponse: (r) {
        final p = r.payload ?? '';
        if (p.isNotEmpty) onOpen?.call(p);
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
      _chatChannel,
      'Messaggi dalla centrale',
      description: 'Messaggi scritti dalla sala nella chat',
      importance: Importance.high,
      playSound: true,
      enableVibration: true,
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
    await _plugin
        .resolvePlatformSpecificImplementation<IOSFlutterLocalNotificationsPlugin>()
        ?.requestPermissions(alert: true, badge: true, sound: true);
  }

  Future<String?> launchPayload() async {
    try {
      final d = await _plugin.getNotificationAppLaunchDetails();
      if (d != null && d.didNotificationLaunchApp) return d.notificationResponse?.payload;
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
        iOS: DarwinNotificationDetails(
            presentAlert: true, presentSound: true, presentBanner: true),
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
        iOS: DarwinNotificationDetails(presentAlert: true, presentBanner: true),
      ),
    );
  }

  Future<void> clearProblem() => cancel(problemId);

  /// Messaggio della sala: suona come un messaggio, toccandolo si apre la chat.
  Future<void> chat(String author, String text) async {
    await init();
    await _plugin.show(
      id: chatId,
      title: author.isEmpty ? 'Messaggio dalla centrale' : 'Messaggio da $author',
      body: text,
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails(_chatChannel, 'Messaggi dalla centrale',
            importance: Importance.high,
            priority: Priority.high,
            category: AndroidNotificationCategory.message,
            styleInformation: BigTextStyleInformation(text)),
        iOS: const DarwinNotificationDetails(presentAlert: true, presentSound: true, presentBanner: true),
      ),
      payload: chatPayload,
    );
  }

  Future<void> clearChat() => cancel(chatId);

  /// La centrale ha inviato o cambiato i turni: toccandola si aprono «I miei turni».
  Future<void> rota() async {
    await init();
    await _plugin.show(
      id: rotaId,
      title: 'Turni aggiornati',
      body: 'Turni nuovi o cambiati: aprili per vederli.',
      notificationDetails: const NotificationDetails(
        android: AndroidNotificationDetails(_chatChannel, 'Messaggi dalla centrale',
            importance: Importance.high, priority: Priority.high),
        iOS: DarwinNotificationDetails(presentAlert: true, presentSound: true, presentBanner: true),
      ),
      payload: rotaPayload,
    );
  }

  Future<void> clearRota() => cancel(rotaId);
}
