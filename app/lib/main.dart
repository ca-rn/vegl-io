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
  final centrale = Centrale();
  runApp(VeglioApp(centrale: centrale));
  await centrale.boot();
}

class VeglioApp extends StatefulWidget {
  const VeglioApp({super.key, required this.centrale});
  final Centrale centrale;

  @override
  State<VeglioApp> createState() => _VeglioAppState();
}

class _VeglioAppState extends State<VeglioApp> {
  final _nav = GlobalKey<NavigatorState>();

  @override
  void initState() {
    super.initState();
    // tocco su una notifica di allarme: apre la scheda dell'allarme
    Alerts.instance.onOpen = (id) {
      final c = widget.centrale;
      Desktop.instance.bringToFront();
      final e = c.pending.where((x) => x.id == id).firstOrNull ??
          c.events.where((x) => x.id == id).firstOrNull ??
          AlarmEvent({'id': id});
      if (c.signedIn) {
        _nav.currentState?.push(MaterialPageRoute(builder: (_) => EventScreen(centrale: c, event: e)));
      }
    };
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Vegl-IO',
      navigatorKey: _nav,
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: _wrap(ListenableBuilder(
          listenable: widget.centrale,
          builder: (context, _) {
            final c = widget.centrale;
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
