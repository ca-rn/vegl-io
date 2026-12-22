// Vegl-IO Guardie — app Android per le guardie: servizio, interventi, giri ronda. © CA-RN.COM
import 'package:flutter/material.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';
import 'package:veglio_core/theme.dart';

import 'model.dart';
import 'notify.dart';
import 'screens/home.dart';
import 'screens/job.dart';
import 'screens/login.dart';
import 'service.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterForegroundTask.initCommunicationPort();
  ShiftService.init();
  try {
    await Notify.instance.init();
  } catch (e) {
    debugPrint('notifiche non disponibili: $e');
  }
  final g = Guard();
  runApp(GuardApp(g: g, openFirst: await Notify.instance.launchJobId()));
  await g.boot();
}

class GuardApp extends StatefulWidget {
  const GuardApp({super.key, required this.g, this.openFirst});
  final Guard g;

  /// Intervento da aprire subito: l'app è stata avviata toccando la sua notifica.
  final int? openFirst;

  @override
  State<GuardApp> createState() => _GuardAppState();
}

class _GuardAppState extends State<GuardApp> with WidgetsBindingObserver {
  final _nav = GlobalKey<NavigatorState>();
  int? _toOpen;

  Guard get g => widget.g;

  @override
  void initState() {
    super.initState();
    _toOpen = widget.openFirst;
    Notify.instance.onOpen = (id) {
      _toOpen = id;
      _openPending();
    };
    g.addListener(_onModel);
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    g.removeListener(_onModel);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // tornando nell'app si aggiorna subito
    if (state == AppLifecycleState.resumed) g.sync(refresh: true);
  }

  bool _wasIn = false;

  void _onModel() {
    // sessione finita: si torna alla prima schermata (l'accesso), senza lasciare aperti intervento o giro
    final inNow = g.signedIn && g.view != null;
    if (_wasIn && !inNow) _nav.currentState?.popUntil((r) => r.isFirst);
    _wasIn = inNow;
    _openPending();
  }

  void _openPending() {
    final id = _toOpen;
    if (id == null || g.loading || !g.signedIn || g.view == null) return;
    _toOpen = null;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _nav.currentState?.push(MaterialPageRoute(builder: (_) => JobScreen(g: g, jobId: id)));
    });
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Vegl-IO Guardie',
      navigatorKey: _nav,
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      // indietro manda l'app in secondo piano invece di chiuderla (il servizio resta attivo)
      home: WithForegroundTask(
        child: ListenableBuilder(
          listenable: g,
          builder: (context, _) {
            if (g.loading) return const Scaffold(body: Center(child: CircularProgressIndicator()));
            if (!g.signedIn || g.view == null) return LoginScreen(key: ValueKey(g.loginMessage), g: g);
            return HomeScreen(g: g);
          },
        ),
      ),
    );
  }
}
