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

  // Le stesse richieste delle schermate Guardie, Impianti, Sistema e della scheda allarme:
  // se la centrale cambia forma ai dati, questa prova se ne accorge prima dell'app.
  test('schermate della sala: guardie, giri, impianto, stato del sistema', () async {
    final api = Api(normalizeServer(url!));
    await api.login(user, pass);
    Map<String, dynamic> m(Object? v) => (v as Map).cast<String, dynamic>();
    List<Map<String, dynamic>> l(Object? v) => (v as List).whereType<Map>().map((x) => x.cast<String, dynamic>()).toList();

    final g = m(await api.send('GET', '/api/guards'));
    expect(g['positions'], isTrue);
    final guards = l(g['guards']);
    expect(guards, isNotEmpty);
    for (final x in guards) {
      expect(x.keys, containsAll(['id', 'name', 'shift', 'position', 'jobs', 'run', 'connected']));
    }
    expect(l(m(await api.send('GET', '/api/rounds'))['rounds']), isNotEmpty);
    expect(m(await api.send('GET', '/api/runs', query: {'limit': '40'}))['runs'], isA<List>());

    final customers = l(m(await api.send('GET', '/api/customers'))['customers']);
    expect(customers, isNotEmpty);
    final cu = m(await api.send('GET', '/api/customers/${customers.first['id']}'));
    expect(cu['contact_list'], isA<List>());
    expect(cu['camera_list'], isA<List>());
    final evs = await api.send('GET', '/api/events', query: {'account': '${cu['account']}', 'limit': '40'});
    expect(evs, isA<List>());

    final dash = m(await api.send('GET', '/api/dashboard'));
    expect(dash.keys, containsAll(['today', 'operators', 'dispatches', 'node']));
    expect(l(m(await api.send('GET', '/api/receivers'))['receivers']), isNotEmpty);
    expect(m(await api.send('GET', '/api/backups'))['backups'], isA<List>());
    expect(m(await api.send('GET', '/api/security/incidents'))['incidents'], isA<List>());
    await api.logout();
  }, skip: skip);

  test('allarme: manda una guardia con l\'app e una pattuglia senza, segui i passi in tempo reale', () async {
    final api = Api(normalizeServer(url!));
    await api.login(user, pass);
    final got = Completer<AlarmEvent>();
    final dispatchMsgs = <Map>[];
    final online = Completer<void>();
    final link = LiveLink(api, onMessage: (msg) {
      if (msg['type'] == 'event') {
        final e = AlarmEvent((msg['event'] as Map).cast<String, dynamic>());
        if (int.tryParse(e.zone) == 11 && e.account == '1003' && e.pending && !got.isCompleted) got.complete(e);
      }
      if (msg['type'] == 'dispatch') dispatchMsgs.add(msg['dispatch'] as Map);
    }, onState: (s, _) {
      if (s == LinkState.online && !online.isCompleted) online.complete();
    }, onCatchUp: (_) async {})
      ..start();
    await online.future.timeout(const Duration(seconds: 15));
    await sendSia('1003', 'Nri2/BA11', 4343);
    final e = await got.future.timeout(const Duration(seconds: 15));

    final guards = ((await api.send('GET', '/api/guards') as Map)['guards'] as List).cast<Map>();
    final free = guards.firstWhere((x) => x['shift'] != null && (x['jobs'] as List).isEmpty);
    final d1 = (await api.send('POST', '/api/events/${e.id}/dispatch', body: {'guard_id': free['id']}) as Map);
    expect(d1['guard_id'], free['id']);
    final d2 = (await api.send('POST', '/api/events/${e.id}/dispatch', body: {'patrol': 'Pattuglia 7'}) as Map);
    expect(d2['guard_id'], isNull);

    // la lista guardie mostra l'intervento sulla guardia scelta
    final after = ((await api.send('GET', '/api/guards') as Map)['guards'] as List).cast<Map>();
    expect((after.firstWhere((x) => x['id'] == free['id'])['jobs'] as List).map((j) => j['id']), contains(d1['id']));

    await api.send('POST', '/api/dispatches/${d2['id']}/arrive');
    await api.send('POST', '/api/dispatches/${d2['id']}/end', body: {'report': 'tutto chiuso, nessun segno di effrazione'});
    await api.send('POST', '/api/dispatches/${d1['id']}/end', body: {'report': 'chiuso dalla sala'});
    final det = await api.eventDetail(e.id);
    final ds = (det['dispatches'] as List).cast<Map>();
    expect(ds.map((d) => d['id']), containsAll([d1['id'], d2['id']]));
    expect(ds.every((d) => d['ended_at'] != null), isTrue);
    expect(ds.firstWhere((d) => d['id'] == d2['id'])['arrived_at'], isNotNull);

    // ogni passo arriva anche in tempo reale (la scheda aperta si aggiorna da sola)
    await Future<void>.delayed(const Duration(seconds: 2));
    expect(dispatchMsgs.where((d) => d['id'] == d2['id']).length, greaterThanOrEqualTo(3));
    await api.closeEvent(e.id, 'test', 'chiuso dalla prova');
    await link.stop();
    await api.logout();
  }, skip: skip, timeout: const Timeout(Duration(minutes: 2)));

  test('una guardia non entra nelle schermate della sala', () async {
    final lines = File(env['VEGLIO_CREDS']!).readAsLinesSync();
    final i = lines.indexWhere((l) => l.startsWith('Guardie'));
    final rest = lines.skip(i + 1).toList();
    String val(String k) => rest.firstWhere((l) => l.startsWith('$k:')).split(':').skip(1).join(':').trim();
    final api = Api(normalizeServer(url!));
    await api.login(val('utente'), val('password'));
    for (final path in ['/api/guards', '/api/events', '/api/customers', '/api/receivers', '/api/backups']) {
      await expectLater(api.send('GET', path),
          throwsA(isA<ApiError>().having((x) => x.status, 'status', 403)), reason: path);
    }
    await api.logout();
  }, skip: skip);
}
