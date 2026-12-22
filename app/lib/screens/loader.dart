import 'dart:async';

import 'package:flutter/widgets.dart';

import '../api.dart';
import '../centrale.dart';

/// Schermata che legge i suoi dati dalla centrale e li rilegge quando arriva un cambio
/// in tempo reale che la riguarda (per esempio «guards» o «dispatch»).
mixin LiveLoad<T extends StatefulWidget> on State<T> {
  Centrale get centrale;
  Set<String> get topics;
  Future<void> load();

  Object? loadError;
  bool loaded = false;
  StreamSubscription<String>? _sub;
  Timer? _later;

  void startLive() {
    _sub = centrale.changes.listen((t) {
      if (!topics.contains(t)) return;
      // più cambi ravvicinati (es. posizioni di più guardie): una sola rilettura
      _later?.cancel();
      _later = Timer(const Duration(milliseconds: 800), reload);
    });
    reload();
  }

  Future<void> reload() async {
    try {
      await load();
      if (mounted) {
        setState(() {
          loadError = null;
          loaded = true;
        });
      }
    } on SessionEnded {
      // la schermata principale torna all'accesso da sola
    } catch (e) {
      if (mounted) setState(() => loadError = e);
    }
  }

  void stopLive() {
    _sub?.cancel();
    _later?.cancel();
  }
}

List<Map<String, dynamic>> rows(Object? v) =>
    ((v as List?) ?? const []).whereType<Map>().map((m) => m.cast<String, dynamic>()).toList();
