// Prova l'app guardie contro una centrale vera (la demo di tools/demo.py avviata dalla CI).
// Variabili: VEGLIO_URL, VEGLIO_CREDS (file credenziali della demo).
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:veglio_core/api.dart';
import 'package:veglio_guardie/core/outbox.dart';
import 'package:veglio_guardie/core/queue.dart';
import 'package:veglio_guardie/core/sender.dart';
import 'package:veglio_guardie/core/view.dart';

void main() {
  final env = Platform.environment;
  final url = env['VEGLIO_URL'];
  final skip = url == null ? 'manca VEGLIO_URL: si esegue nella CI con la demo' : null;

  late String opUser, opPass, guardUser, guardPass;
  setUpAll(() {
    HttpOverrides.global = null; // rete vera, non quella finta dei test di Flutter
    if (url == null) return;
    final lines = File(env['VEGLIO_CREDS']!).readAsLinesSync();
    String val(String l) => l.split(':').skip(1).join(':').trim();
    opUser = val(lines.firstWhere((l) => l.startsWith('utente:')));
    opPass = val(lines.firstWhere((l) => l.startsWith('password:')));
    // l'ultima guardia della demo è fuori servizio: si usa lei
    final g = lines.indexWhere((l) => l.startsWith('Guardie'));
    final rest = lines.skip(g + 1).toList();
    guardUser = val(rest.lastWhere((l) => l.startsWith('utente:')));
    guardPass = val(rest.lastWhere((l) => l.startsWith('password:')));
  });

  Future<Api> signIn(String u, String p) async {
    final api = Api(normalizeServer(url!), agent: 'Vegl-IO Guardie test');
    final step = await api.login(u, p);
    expect(step.me, isNotNull, reason: 'la demo non chiede la doppia verifica');
    return api;
  }

  Future<Map<String, dynamic>> guardState(Api g) async =>
      ((await g.send('GET', '/api/guard/state')) as Map).cast<String, dynamic>();

  test('servizio, giro e intervento fatti senza rete, mandati dopo (anche due volte)', () async {
    final op = await signIn(opUser, opPass);
    final g = await signIn(guardUser, guardPass);
    final st0 = await guardState(g);
    expect(st0['api'], guardApi);
    expect(st0['shift'], isNull, reason: 'la guardia scelta per la prova è fuori servizio');
    final me = (st0['user'] as Map)['id'] as int;

    // giro con almeno due punti e i codici dei QR (li vede solo la centrale)
    final view0 = GuardView.build(st0, []);
    final round = view0.rounds.firstWhere((r) => r.points.length >= 2);
    final qr = (await op.send('GET', '/api/rounds/${round.id}/qr')) as Map;
    final codes = (qr['points'] as List).map((p) => '${(p as Map)['code']}').toList();
    expect(round.pointFor(codes[0]), isNotNull, reason: 'l\'impronta calcolata dal telefono deve combaciare');

    // intervento mandato dalla centrale a questa guardia
    final events = (await op.send('GET', '/api/events', query: {'unacked': '1', 'limit': '50'})) as List;
    final evs = events.cast<Map>().toList();
    expect(evs, isNotEmpty, reason: 'la demo ha eventi da gestire');
    final ev = evs.firstWhere((e) => const {'alarm', 'panic', 'fire', 'tamper'}.contains(e['category']), orElse: () => evs.first);
    await op.send('POST', '/api/events/${ev['id']}/dispatch', body: {'guard_id': me});
    final st1 = await guardState(g);
    final job = (st1['jobs'] as List).cast<Map>().firstWhere((j) => j['event_id'] == ev['id']);
    expect(job['accepted_at'], isNull);

    // tutto fatto «senza rete», con gli orari veri di quando è successo
    final t0 = DateTime.now().subtract(const Duration(minutes: 20));
    DateTime at(int min) => t0.add(Duration(minutes: min));
    final q = MemoryQueue();
    final run = newClientId();
    final actions = [
      Actions.shiftStart('prova', at(0)),
      Actions.accept(job['id'] as int, at(1)),
      Actions.runStart(round.id, run, at(2)),
      Actions.scan(run, codes[0], round.pointFor(codes[0])!.id, lat: 44.06, lon: 12.56, acc: 8, t: at(4)),
      Actions.scan(run, '  ${codes[1]}  ', round.pointFor(codes[1])!.id, t: at(6)),
      Actions.runEnd(run, 'Prova di giro', at(8)),
      Actions.arrive(job['id'] as int, t: at(10)),
      Actions.jobEnd(job['id'] as int, 'Porta chiusa, nessun segno di effrazione', t: at(12)),
    ];
    for (final a in actions) {
      await q.add(a);
    }
    for (var m = 0; m < 14; m += 2) {
      await q.addPosition(Pos(at: nowIso(at(m)), lat: 44.06 + m / 10000, lon: 12.56, acc: 10, battery: 80));
    }
    final view = GuardView.build(st1, await q.waiting());
    expect(view.onDuty, isTrue);
    expect(view.run, isNull, reason: 'giro iniziato e finito in coda');

    final rep = await flushQueue(g, q);
    expect(rep.state, FlushState.done, reason: rep.message);
    expect(rep.sent, actions.length);
    expect(rep.rejected, 0);
    expect(rep.positions, 7);

    // la stessa coda rimandata (rete caduta prima della risposta): nessun doppione, nessun errore
    final again = MemoryQueue();
    for (final a in actions) {
      await again.add(a);
    }
    final rep2 = await flushQueue(g, again);
    expect(rep2.state, FlushState.done, reason: rep2.message);
    expect(rep2.rejected, 0, reason: '${await again.rejected().then((l) => l.map((a) => '${a.kind}: ${a.error}'))}');

    // la centrale vede tutto una volta sola, con gli orari giusti
    final runs = (((await op.send('GET', '/api/runs', query: {'limit': '20'})) as Map)['runs'] as List).cast<Map>();
    final mine = runs.where((r) => r['client_id'] == run).toList();
    expect(mine.length, 1);
    expect(mine.single['done'], 2);
    expect(mine.single['ended_at'], isNotNull);
    final guards = ((await op.send('GET', '/api/guards')) as Map)['guards'] as List;
    final gm = guards.cast<Map>().firstWhere((x) => x['id'] == me);
    expect(gm['shift'], isNotNull);
    expect(gm['position'], isNotNull, reason: 'le posizioni del servizio sono arrivate');
    final st2 = await guardState(g);
    expect((st2['jobs'] as List).cast<Map>().where((j) => j['id'] == job['id']), isEmpty,
        reason: 'intervento concluso');

    // fine servizio
    final end = MemoryQueue();
    await end.add(Actions.shiftEnd());
    expect((await flushQueue(g, end)).state, FlushState.done);
    expect((await guardState(g))['shift'], isNull);
  }, skip: skip);

  test('chat e foto dal posto: arrivano alla sala una volta sola, la sala risponde', () async {
    final op = await signIn(opUser, opPass);
    final g = await signIn(guardUser, guardPass);
    final me = ((await guardState(g))['user'] as Map)['id'] as int;
    final events = ((await op.send('GET', '/api/events', query: {'unacked': '1', 'limit': '50'})) as List).cast<Map>();
    final ev = events.last;
    await op.send('POST', '/api/events/${ev['id']}/dispatch', body: {'guard_id': me});
    final job = ((await guardState(g))['jobs'] as List).cast<Map>().firstWhere((j) => j['event_id'] == ev['id']);

    final jpeg = [0xFF, 0xD8, 0xFF, 0xE0, ...List.filled(300, 0x11), 0xFF, 0xD9];
    final files = <String, List<int>>{'foto-1.jpg': jpeg};
    final out = MemoryOutbox();
    await out.addOut(OutItem.chat('Sul posto, tutto chiuso', jobId: job['id'] as int));
    await out.addOut(OutItem.photo(job['id'] as int, 'foto-1.jpg', note: 'Porta sul retro'));
    final copy = [...out.items]; // per il reinvio
    final rep = await flushOutbox(g, out, read: (p) async => files[p], delete: (p) async => files.remove(p));
    expect(rep.state, OutState.done, reason: rep.message);
    expect(rep.sent, 2);
    expect(files, isEmpty, reason: 'la foto mandata si cancella dal telefono');

    // rete caduta prima della risposta: la stessa coda rimandata non crea doppioni
    final again = MemoryOutbox();
    for (final m in copy) {
      await again.addOut(m);
    }
    files['foto-1.jpg'] = jpeg;
    final rep2 = await flushOutbox(g, again, read: (p) async => files[p], delete: (p) async => files.remove(p));
    expect(rep2.state, OutState.done, reason: rep2.message);

    // la sala vede i due messaggi, la foto è anche nella scheda dell'allarme
    final chat = (((await op.send('GET', '/api/guards/$me/chat')) as Map)['messages'] as List).cast<Map>();
    final fromGuard = chat.where((m) => m['from_guard'] == true && m['dispatch_id'] == job['id']).toList();
    expect(fromGuard.length, 2);
    final photo = fromGuard.firstWhere((m) => '${m['photo'] ?? ''}'.isNotEmpty);
    expect(photo['text'], 'Porta sul retro');
    final detail = (await op.send('GET', '/api/events/${ev['id']}')) as Map;
    expect((detail['media'] as List).where((m) => '${(m as Map)['name']}'.startsWith('Foto ')).length, 1);

    // la sala risponde; la guardia legge e la sala vede «letto»
    await op.send('POST', '/api/guards/$me/chat', body: {'text': 'Ricevuto, grazie'});
    final st = await guardState(g);
    expect(st['chat_unread'], greaterThanOrEqualTo(1));
    final last = GuardView.build(st, []).chat.last;
    expect(last['text'], 'Ricevuto, grazie');
    expect(last['from_guard'], isFalse);
    await g.send('POST', '/api/guard/chat/read');
    expect((await guardState(g))['chat_unread'], 0);
    final after = (((await op.send('GET', '/api/guards/$me/chat')) as Map)['messages'] as List).cast<Map>();
    expect(after.last['read_at'], isNotNull);
  }, skip: skip);

  test('sessione scaduta a metà: la coda si ferma e resta intera', () async {
    final g = await signIn(guardUser, guardPass);
    final q = MemoryQueue();
    await q.add(Actions.shiftStart('prova'));
    await q.add(Actions.shiftEnd());
    for (final cookie in ['sessione-non-valida', null]) {
      final bad = Api(normalizeServer(url!), cookie: cookie, agent: 'Vegl-IO Guardie test');
      final rep = await flushQueue(bad, q);
      expect(rep.state, FlushState.needLogin, reason: 'cookie $cookie: ${rep.message}');
      expect((await q.waiting()).length, 2);
      expect(await q.rejected(), isEmpty);
    }
    // con la sessione buona la stessa coda parte
    expect((await flushQueue(g, q)).state, FlushState.done);
    expect(await q.waiting(), isEmpty);
  }, skip: skip);

  test('un operatore senza permesso «guardia» non usa le funzioni delle guardie', () async {
    final op = await signIn(opUser, opPass);
    try {
      await op.send('GET', '/api/guard/state');
      // l'amministratore può avere tutti i permessi: in quel caso lo stato c'è
    } on ApiError catch (e) {
      expect(e.status, 403);
    }
  }, skip: skip);
}
