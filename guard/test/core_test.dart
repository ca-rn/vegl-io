// Prove della logica dell'app guardie senza centrale: coda, invio, vista.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:veglio_core/api.dart';
import 'package:veglio_guardie/core/outbox.dart';
import 'package:veglio_guardie/core/queue.dart';
import 'package:veglio_guardie/core/sender.dart';
import 'package:veglio_guardie/core/view.dart';

/// Centrale finta: risponde con [answer] e registra le richieste.
Api fakeApi(http.Response Function(http.Request r) answer, {String? cookie = 'sessione', List<String>? log}) => Api(
      Uri.parse('https://centrale.example'),
      cookie: cookie,
      client: MockClient((r) async {
        log?.add('${r.method} ${r.url.path}');
        return answer(r);
      }),
    );

http.Response json(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

Map<String, dynamic> state() => {
      'api': 2,
      'user': {'id': 7, 'username': 'g', 'full_name': 'Guardia'},
      'shift': null,
      'jobs': [
        {'id': 3, 'site': 'Magazzino', 'sent_at': '2026-12-20T10:00:00+00:00', 'accepted_at': null,
          'arrived_at': null, 'ended_at': null, 'event': {'category': 'alarm'}, 'place': {'name': 'Magazzino'}},
      ],
      'rounds': [
        {'id': 1, 'name': 'Giro notte', 'every_minutes': 60, 'points': [
          {'id': 10, 'position': 0, 'name': 'Cancello', 'qr_hash': qrHash('VP-uno')},
          {'id': 11, 'position': 1, 'name': 'Retro', 'qr_hash': qrHash('VP-due')},
        ]},
      ],
      'run': null,
      'position_seconds': 30,
    };

void main() {
  test('identificativo del telefono: UUID con i trattini, mai solo cifre', () {
    final ids = List.generate(50, (_) => newClientId());
    for (final id in ids) {
      expect(id, matches(RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')));
    }
    expect(ids.toSet().length, 50);
  });

  test('impronta del QR come la centrale (sha256 del testo senza spazi)', () {
    expect(qrHash('  VP-uno\n'), qrHash('VP-uno'));
    expect(qrHash('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
    final r = Round(state()['rounds'][0] as Map<String, dynamic>);
    expect(r.pointFor('VP-due')?.name, 'Retro');
    expect(r.pointFor('VP-altro'), isNull);
    expect(r.whenText, 'Ogni ora');
  });

  test('la vista mostra subito le azioni fatte senza rete', () async {
    final q = MemoryQueue();
    final run = newClientId();
    await q.add(Actions.shiftStart('Android'));
    await q.add(Actions.accept(3));
    await q.add(Actions.runStart(1, run));
    await q.add(Actions.scan(run, 'VP-uno', 10));
    await q.add(Actions.scan(run, 'VP-uno', 10)); // doppia lettura: conta una volta
    var v = GuardView.build(state(), await q.waiting());
    expect(v.onDuty, isTrue);
    expect(v.shiftPending, isTrue);
    expect(v.openJobs.single.acceptedAt, isNotNull);
    expect(v.openJobs.single.pending, isTrue);
    expect(v.run?.key, run);
    expect(v.run?.roundName, 'Giro notte');
    expect(v.run?.donePoints, {10});

    await q.add(Actions.runEnd(run, ''));
    await q.add(Actions.jobEnd(3, 'Tutto chiuso'));
    v = GuardView.build(state(), await q.waiting());
    expect(v.run, isNull);
    expect(v.openJobs, isEmpty);

    await q.add(Actions.shiftEnd());
    expect(GuardView.build(state(), await q.waiting()).onDuty, isFalse);
  });

  test('supporto e firma senza rete: la vista li mostra subito, scelte rapide dalla centrale', () async {
    final q = MemoryQueue();
    await q.add(Actions.accept(3));
    await q.add(Actions.jobSupport(3, 'porta forzata'));
    var v = GuardView.build(state(), await q.waiting());
    expect(v.openJobs.single.supportAt, isNotNull);
    expect(v.openJobs.single.supportNote, 'porta forzata');
    await q.add(Actions.jobEnd(3, 'Falso allarme', signature: 'iVBORw0KGgo='));
    v = GuardView.build(state(), await q.waiting());
    expect(v.jobs.single.signed, isTrue);
    expect((await q.waiting()).last.body['signature'], 'iVBORw0KGgo=');
    final s = state()..['report_choices'] = ['Tutto in ordine', ' ', 'Falso allarme'];
    expect(GuardView.build(s, []).reportChoices, ['Tutto in ordine', 'Falso allarme']);
  });

  test('il giro arrivato dalla centrale continua con le letture in coda', () async {
    final s = state()
      ..['shift'] = {'started_at': '2026-12-20T09:00:00+00:00'}
      ..['run'] = {'id': 5, 'client_id': null, 'round_id': 1, 'round_name': 'Giro notte',
        'started_at': '2026-12-20T09:10:00+00:00', 'scans': [{'point_id': 10}]};
    final q = MemoryQueue();
    final v0 = GuardView.build(s, []);
    expect(v0.run!.key, '5');
    await q.add(Actions.scan(v0.run!.key, 'VP-due', 11));
    expect(GuardView.build(s, await q.waiting()).run!.donePoints, {10, 11});
  });

  test('invio: azioni in ordine, poi le posizioni a blocchi di 500', () async {
    final q = MemoryQueue();
    await q.add(Actions.shiftStart('Android'));
    await q.add(Actions.accept(3));
    for (var i = 0; i < 1200; i++) {
      await q.addPosition(Pos(at: nowIso(), lat: 44.0, lon: 12.0));
    }
    final log = <String>[];
    final sizes = <int>[];
    final api = fakeApi((r) {
      if (r.url.path == '/api/guard/positions') sizes.add(((jsonDecode(r.body) as Map)['points'] as List).length);
      return json({'ok': true});
    }, log: log);
    final rep = await flushQueue(api, q);
    expect(rep.state, FlushState.done);
    expect(rep.sent, 2);
    expect(rep.positions, 1200);
    expect(log.take(2), ['POST /api/guard/shift/start', 'POST /api/guard/jobs/3/accept']);
    expect(sizes, [500, 500, 200]);
    expect(await q.waiting(), isEmpty);
    expect(await q.positionCount(), 0);
  });

  test('senza rete o centrale occupata: si ferma, non perde niente, posizioni ferme', () async {
    for (final status in [500, 502, 503, 408, 429]) {
      final q = MemoryQueue();
      await q.add(Actions.shiftStart('Android'));
      await q.addPosition(Pos(at: nowIso(), lat: 44.0, lon: 12.0));
      final log = <String>[];
      final rep = await flushQueue(fakeApi((_) => json({'error': 'occupata'}, status), log: log), q);
      expect(rep.state, FlushState.offline, reason: 'stato $status');
      expect((await q.waiting()).length, 1);
      expect(await q.positionCount(), 1);
      expect(log, ['POST /api/guard/shift/start'], reason: 'le posizioni aspettano l\'inizio servizio');
    }
    final q = MemoryQueue();
    await q.add(Actions.accept(3));
    final rep = await flushQueue(fakeApi((_) => throw http.ClientException('rete assente')), q);
    expect(rep.state, FlushState.offline);
    expect((await q.waiting()).length, 1);
  });

  test('una risposta che non è della centrale non conferma l\'azione', () async {
    final q = MemoryQueue();
    await q.add(Actions.accept(3));
    final rep = await flushQueue(fakeApi((_) => http.Response('<html>portale wifi</html>', 200)), q);
    expect(rep.state, FlushState.offline);
    expect((await q.waiting()).length, 1);
  });

  test('sessione scaduta (con o senza cookie): ci si ferma e la coda resta', () async {
    for (final cookie in ['vecchio', null]) {
      final q = MemoryQueue();
      await q.add(Actions.accept(3));
      await q.add(Actions.accept(4));
      final rep = await flushQueue(fakeApi((_) => json({'error': 'Accesso richiesto'}, 401), cookie: cookie), q);
      expect(rep.state, FlushState.needLogin, reason: 'cookie $cookie');
      expect((await q.waiting()).length, 2);
      expect(await q.rejected(), isEmpty);
    }
  });

  test('permesso negato: ci si ferma e si mostra il motivo', () async {
    final q = MemoryQueue();
    await q.add(Actions.accept(3));
    final rep = await flushQueue(fakeApi((_) => json({'error': 'Serve la doppia verifica'}, 403)), q);
    expect(rep.state, FlushState.blocked);
    expect(rep.message, contains('doppia verifica'));
    expect((await q.waiting()).length, 1);
  });

  test('giro rifiutato: vanno tra le non accettate inizio, letture e fine, il resto parte', () async {
    final q = MemoryQueue();
    final run = newClientId();
    await q.add(Actions.runStart(1, run));
    await q.add(Actions.scan(run, 'VP-uno', 10));
    await q.add(Actions.runEnd(run, ''));
    await q.add(Actions.accept(3));
    final log = <String>[];
    final rep = await flushQueue(
        fakeApi((r) => r.url.path.contains('/rounds/') ? json({'error': 'Hai già un giro in corso'}, 409) : json({}),
            log: log),
        q);
    expect(rep.state, FlushState.done);
    expect(rep.rejected, 1);
    expect(rep.sent, 1);
    expect(log, ['POST /api/guard/rounds/1/start', 'POST /api/guard/jobs/3/accept']);
    final rej = await q.rejected();
    expect(rej.map((a) => a.kind), ['run_start', 'scan', 'run_end']);
    expect(rej.first.error, contains('già un giro'));
  });

  test('lettura rifiutata: solo quella va tra le non accettate', () async {
    final q = MemoryQueue();
    await q.add(Actions.scan('5', 'VP-x', 10));
    await q.add(Actions.runEnd('5', ''));
    final rep = await flushQueue(
        fakeApi((r) => r.url.path.endsWith('/scan') ? json({'error': 'QR non di questo giro'}, 422) : json({})), q);
    expect(rep.state, FlushState.done);
    expect((await q.rejected()).single.kind, 'scan');
    expect(await q.waiting(), isEmpty);
  });

  test('posizione: più spesso durante un intervento non concluso', () {
    expect(gpsSeconds(null), 10);
    expect(gpsSeconds({'position_seconds': 20, 'position_seconds_job': 5, 'jobs': []}), 20);
    expect(gpsSeconds({'position_seconds': 20, 'position_seconds_job': 5, 'jobs': [{'ended_at': null}]}), 5);
    expect(gpsSeconds({'position_seconds': 20, 'position_seconds_job': 5, 'jobs': [{'ended_at': 'x'}]}), 20);
    expect(gpsSeconds({'position_seconds': 1, 'position_seconds_job': 0}), 10); // valori assurdi: quelli normali
    expect(gpsSeconds({'position_seconds': 4, 'position_seconds_job': 8, 'jobs': [{'ended_at': null}]}), 4);
  });

  test('chat: messaggi della centrale senza doppioni, poi quelli ancora sul telefono', () {
    final list = mergeChat([
      {'id': 2, 'text': 'due', 'from_guard': false},
      {'id': 1, 'text': 'uno', 'from_guard': true},
      {'id': 2, 'text': 'due', 'from_guard': false},
    ], [ChatMsg({'text': 'in coda', 'from_guard': true}, pending: true)]);
    expect(list.map((m) => m.text), ['uno', 'due', 'in coda']);
    expect(list.last.pending, isTrue);
    expect(list.first.mine, isTrue);
  });

  test('messaggi e foto: una foto rifiutata non ferma i messaggi, il file si cancella dopo l\'invio', () async {
    final out = MemoryOutbox();
    final jpeg = [0xFF, 0xD8, 0xFF, 0xE0, 1, 2, 3, 4];
    final files = {'/foto/a.jpg': jpeg, '/foto/b.jpg': jpeg};
    await out.addOut(OutItem.photo(3, '/foto/a.jpg', note: 'Porta aperta'));
    await out.addOut(OutItem.chat('Sono sul posto', jobId: 3));
    await out.addOut(OutItem.photo(9, '/foto/b.jpg'));
    await out.addOut(OutItem.photo(3, '/foto/sparita.jpg'));
    final log = <String>[];
    final types = <String?>[];
    final rep = await flushOutbox(
      fakeApi((r) {
        types.add(r.headers['Content-Type']);
        if (r.url.path.contains('/jobs/9/')) return json({'error': 'Intervento non trovato'}, 404);
        return json({'id': 1});
      }, log: log),
      out,
      read: (p) async => files[p],
      delete: (p) async => files.remove(p),
    );
    expect(rep.state, OutState.done);
    expect(rep.sent, 2);
    expect(rep.rejected, 2);
    expect(log, ['POST /api/guard/jobs/3/photo', 'POST /api/guard/chat', 'POST /api/guard/jobs/9/photo']);
    expect(types.first, 'image/jpeg');
    expect(files.containsKey('/foto/a.jpg'), isFalse); // mandata: cancellata
    expect(files.containsKey('/foto/b.jpg'), isTrue); // rifiutata: resta finché la guardia non la toglie
    expect((await out.outRejected()).map((m) => m.error), ['Intervento non trovato', 'La foto non è più sul telefono']);
    expect(await out.outWaiting(), isEmpty);
  });

  test('messaggi senza rete: restano in coda nello stesso ordine', () async {
    final out = MemoryOutbox();
    await out.addOut(OutItem.chat('uno'));
    await out.addOut(OutItem.chat('due'));
    final rep = await flushOutbox(fakeApi((r) => json({'error': 'occupata'}, 503)), out,
        read: (_) async => null, delete: (_) async {});
    expect(rep.state, OutState.offline);
    expect((await out.outWaiting()).map((m) => m.text), ['uno', 'due']);
  });

  test('foto: solo JPEG e PNG veri', () {
    expect(photoType([0xFF, 0xD8, 0xFF, 0xE1, 0]), 'image/jpeg');
    expect(photoType([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0]), 'image/png');
    expect(photoType('<html>'.codeUnits), isNull);
  });
}
