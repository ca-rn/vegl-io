// Vegl-IO — app della centrale operativa. © CA-RN.COM
import 'package:flutter/material.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';

import 'alerts.dart';
import 'background.dart';
import 'centrale.dart';
import 'desktop.dart';
import 'models.dart';
import 'screens/event.dart';
import 'screens/home.dart';
import 'screens/login.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (AndroidService.supported) {
    FlutterForegroundTask.initCommunicationPort();
    AndroidService.init();
  }
  await Desktop.instance.init();
  try {
    await Alerts.instance.init();
  } catch (e) {
    debugPrint('notifiche non disponibili: $e');
  }
  final centrale = Centrale();
  runApp(VeglioApp(centrale: centrale, openFirst: await Alerts.instance.launchEventId()));
  await centrale.boot();
}

class VeglioApp extends StatefulWidget {
  const VeglioApp({super.key, required this.centrale, this.openFirst});
  final Centrale centrale;

  /// Allarme da aprire subito: l'app è stata avviata toccando la sua notifica.
  final int? openFirst;

  @override
  State<VeglioApp> createState() => _VeglioAppState();
}

class _VeglioAppState extends State<VeglioApp> {
  final _nav = GlobalKey<NavigatorState>();
  int? _toOpen;

  Centrale get c => widget.centrale;

  @override
  void initState() {
    super.initState();
    _toOpen = widget.openFirst;
    // tocco su una notifica di allarme: apre la scheda appena l'utente è dentro
    Alerts.instance.onOpen = (id) {
      Desktop.instance.bringToFront();
      _toOpen = id;
      _openPending();
    };
    c.addListener(_onModel);
  }

  @override
  void dispose() {
    c.removeListener(_onModel);
    super.dispose();
  }

  bool _wasIn = false;

  void _onModel() {
    // sessione finita o uscita: si chiudono le schede aperte sopra (allarme, impianto), si torna all'accesso
    final inNow = c.signedIn;
    if (_wasIn && !inNow) _nav.currentState?.popUntil((r) => r.isFirst);
    _wasIn = inNow;
    _openPending();
  }

  void _openPending() {
    final id = _toOpen;
    if (id == null || c.loading || !c.signedIn) return;
    _toOpen = null;
    final e = c.pending.where((x) => x.id == id).firstOrNull ??
        c.events.where((x) => x.id == id).firstOrNull ??
        AlarmEvent({'id': id});
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _nav.currentState?.push(MaterialPageRoute(builder: (_) => EventScreen(centrale: c, event: e)));
    });
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Vegl-IO',
      navigatorKey: _nav,
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: _wrap(ListenableBuilder(
        listenable: c,
        builder: (context, _) {
          if (c.loading) {
            return const Scaffold(body: Center(child: CircularProgressIndicator()));
          }
          if (!c.signedIn) return LoginScreen(key: ValueKey(c.sessionMessage), centrale: c);
          return HomeScreen(centrale: c);
        },
      )),
    );
  }

  // Android: tornando indietro l'app va in secondo piano invece di chiudersi (il servizio resta attivo)
  Widget _wrap(Widget child) => AndroidService.supported ? WithForegroundTask(child: child) : child;
}
