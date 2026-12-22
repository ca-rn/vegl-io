// Prova l'app contro una centrale vera (la demo di tools/demo.py avviata dalla CI).
// Variabili: VEGLIO_URL, VEGLIO_CREDS (file credenziali della demo), VEGLIO_REPO (cartella del progetto).
import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:veglio/api.dart';
import 'package:veglio/live.dart';
import 'package:veglio/models.dart';

void main() {
  final env = Platform.environment;
  final url = env['VEGLIO_URL'];
  final skip = url == null ? 'manca VEGLIO_URL: si esegue nella CI con la demo' : null;

  late String user, pass;
  setUpAll(() {
    HttpOverrides.global = null; // rete vera, non quella finta dei test di Flutter
    if (url == null) return;
    final lines = File(env['VEGLIO_CREDS']!).readAsLinesSync();
    String val(String k) => lines.firstWhere((l) => l.startsWith('$k:')).split(':').skip(1).join(':').trim();
    user = val('utente');
    pass = val('password');
  });

  Future<void> sendSia(String account, String data, int seq) async {
    final r = await Process.run('python3', [
      '-c',
      'import socket,sys; sys.path.insert(0,"."); from siaip import dc09; '
          's=socket.create_connection(("127.0.0.1",11001),timeout=5); '
          's.sendall(dc09.build_frame("SIA-DCS",$seq,"$account","$data")); s.recv(4096)',
    ], workingDirectory: env['VEGLIO_REPO']);
    expect(r.exitCode, 0, reason: '${r.stderr}');
  }

  test('password sbagliata: errore chiaro, nessuna sessione', () async {
    final api = Api(normalizeServer(url!));
    await expectLater(api.login(user, 'sbagliata-davvero'), throwsA(isA<ApiError>()));
    expect(api.cookie, isNull);
  }, skip: skip);

  test('accesso, allarme in tempo reale, presa in carico, chiusura, uscita', () async {
    final api = Api(normalizeServer(url!), agent: 'Vegl-IO test');
    final step = await api.login(user, pass);
    expect(step.me, isNotNull, reason: 'la demo non chiede la doppia verifica');
    expect(api.cookie, isNotNull);
    expect(step.me!.can('events.handle'), isTrue);

    final pending = await api.events(pendingOnly: true);
    expect(pending.every((e) => e.pending), isTrue);
    expect(await api.plants(), isNotEmpty);

    final got = Completer<AlarmEvent>();
    final states = <LinkState>[];
    final caught = Completer<List<AlarmEvent>>();
    final link = LiveLink(api, onState: (s, _) => states.add(s), onCatchUp: (p) async {
      if (!caught.isCompleted) caught.complete(p);
    }, onMessage: (m) {
      if (m['type'] == 'event') {
        final e = AlarmEvent((m['event'] as Map).cast<String, dynamic>());
        if (int.tryParse(e.zone) == 7 && e.account == '1003' && !got.isCompleted) got.complete(e);
      }
    })
      ..start();
    await caught.future.timeout(const Duration(seconds: 15));
    expect(states, contains(LinkState.online));

    await sendSia('1003', 'Nri1/BA07', 4242);
    final e = await got.future.timeout(const Duration(seconds: 15));
    expect(e.pending, isTrue);
    expect(e.category, 'alarm');

    await api.take(e.id);
    var d = await api.eventDetail(e.id);
    expect((d['event'] as Map)['taken_by'], user);
    await api.note(e.id, 'verificato dalla prova automatica');
    await api.closeEvent(e.id, 'test', 'chiuso dalla prova');
    d = await api.eventDetail(e.id);
    expect((d['event'] as Map)['acked_at'], isNotNull);
    expect((d['event'] as Map)['outcome'], 'test');

    // uscita: la sessione non vale più e il collegamento lo capisce da solo
    final cookie = api.cookie;
    await link.stop();
    await api.logout();
    final old = Api(normalizeServer(url), cookie: cookie);
    await expectLater(old.me(), throwsA(isA<SessionEnded>()));
    final ended = Completer<void>();
    LiveLink(old, onMessage: (_) {}, onState: (s, _) {
      if (s == LinkState.ended && !ended.isCompleted) ended.complete();
    }).start();
    await ended.future.timeout(const Duration(seconds: 10));
  }, skip: skip, timeout: const Timeout(Duration(minutes: 2)));
}
