// Collegamento in tempo reale con la centrale: si riconnette da solo, recupera gli allarmi
// arrivati mentre era scollegato e si ferma solo quando la sessione non vale più.
// Puro Dart: lo usa l'interfaccia e il servizio Android.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'api.dart';
import 'models.dart';

enum LinkState { connecting, online, offline, ended }

class LiveLink {
  LiveLink(
    this.api, {
    required this.onMessage,
    required this.onState,
    this.onCatchUp,
    this.keepAlive = const Duration(minutes: 10),
  });

  final Api api;
  final void Function(Map<String, dynamic> msg) onMessage;
  final void Function(LinkState state, String detail) onState;

  /// Allarmi ancora da gestire, letti a ogni (ri)collegamento: il WebSocket non rimanda
  /// gli eventi persi mentre si era scollegati.
  final Future<void> Function(List<AlarmEvent> pending)? onCatchUp;

  /// Ogni quanto controllare la sessione (tiene anche viva la sessione oltre il tempo di inattività).
  final Duration keepAlive;

  LinkState state = LinkState.connecting;
  DateTime? offlineSince;
  WebSocket? _ws;
  bool _stopped = false;
  bool _running = false;
  bool _sessionGone = false;
  Timer? _ping;
  Completer<void>? _wake;

  void _set(LinkState s, [String detail = '']) {
    if (s == LinkState.offline) {
      offlineSince ??= DateTime.now();
    } else if (s == LinkState.online) {
      offlineSince = null;
    }
    state = s;
    onState(s, detail);
  }

  /// Avvia il ciclo di collegamento (non attende la fine).
  void start() {
    if (_running) return;
    _stopped = false;
    _running = true;
    unawaited(_loop().whenComplete(() => _running = false));
  }

  Future<void> stop() async {
    _stopped = true;
    _ping?.cancel();
    _wake?.complete();
    await _ws?.close(1000);
  }

  /// Riprova subito (per esempio quando torna la rete o l'app torna in primo piano).
  void retryNow() {
    if (_wake != null && !_wake!.isCompleted) _wake!.complete();
  }

  Future<void> _loop() async {
    var attempt = 0;
    while (!_stopped) {
      _set(state == LinkState.offline ? LinkState.offline : LinkState.connecting);
      try {
        final ws = await api.openLive();
        if (_stopped) {
          await ws.close(1000);
          break;
        }
        _ws = ws;
        attempt = 0;
        _set(LinkState.online);
        _ping = Timer.periodic(keepAlive, (_) => _checkSession());
        try {
          await onCatchUp?.call(await api.events(pendingOnly: true, limit: 500));
        } on SessionEnded {
          rethrow;
        } catch (_) {
          // il recupero riprova al prossimo collegamento; intanto gli eventi nuovi arrivano lo stesso
        }
        await for (final data in ws) {
          if (data is! String) continue;
          try {
            final m = jsonDecode(data);
            if (m is Map) onMessage(m.cast<String, dynamic>());
          } on FormatException {
            continue;
          }
        }
        _ping?.cancel();
        _ws = null;
        if (_sessionGone || ws.closeCode == 4001) throw const SessionEnded();
        if (!_stopped) _set(LinkState.offline, 'Collegamento interrotto');
      } on SessionEnded catch (e) {
        _ping?.cancel();
        _ws = null;
        _stopped = true;
        _set(LinkState.ended, e.message);
        return;
      } catch (e) {
        _ping?.cancel();
        _ws = null;
        if (_stopped) break;
        _set(LinkState.offline, e is ApiError ? e.message : 'Centrale non raggiungibile');
      }
      if (_stopped) break;
      // attesa crescente: 2, 4, 8 … fino a 60 secondi, con un po' di variazione
      attempt = min(attempt + 1, 6);
      final wait = Duration(milliseconds: min(60000, 1000 * (1 << attempt)) + Random().nextInt(1000));
      _wake = Completer<void>();
      await Future.any([_wake!.future, Future<void>.delayed(wait)]);
    }
  }

  Future<void> _checkSession() async {
    try {
      await api.me();
    } on SessionEnded {
      _sessionGone = true;
      await _ws?.close(1000);
    } catch (_) {
      // rete assente: ci pensa il WebSocket a chiudersi e a riprovare
    }
  }
}
