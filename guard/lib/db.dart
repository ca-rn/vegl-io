// Archivio sul telefono: coda delle azioni, posizioni da mandare, messaggi e foto per la sala
// e ultimo stato letto.
// Lo aprono sia l'app sia il servizio del turno (due isolate): non si chiude mai.
// Tutto è separato per centrale e utente, così un cambio di utente non mescola i dati.
import 'dart:convert';

import 'package:path/path.dart' as p;
import 'package:sqflite/sqflite.dart';

import 'core/outbox.dart';
import 'core/queue.dart';

Database? _db;

Future<Database> openDb() async {
  if (_db != null) return _db!;
  _db = await openDatabase(
    p.join(await getDatabasesPath(), 'guardie.db'),
    version: 2,
    singleInstance: true,
    onConfigure: (db) async {
      // l'altro isolate può avere il file occupato per un attimo: si aspetta invece di fallire
      await db.rawQuery('PRAGMA busy_timeout = 5000');
    },
    onCreate: (db, _) async {
      await db.execute('CREATE TABLE actions(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, '
          'kind TEXT NOT NULL, path TEXT NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL, '
          'grp TEXT NOT NULL DEFAULT \'\', error TEXT)');
      await db.execute('CREATE TABLE positions(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, '
          'at TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, acc REAL, speed REAL, battery INTEGER)');
      await _createOutbox(db);
      await db.execute('CREATE TABLE kv(scope TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, PRIMARY KEY(scope, k))');
    },
    onUpgrade: (db, from, _) async {
      if (from < 2) await _createOutbox(db);
    },
  );
  return _db!;
}

/// Messaggi e foto per la sala (dalla versione 2 dell'archivio).
Future<void> _createOutbox(Database db) => db.execute('CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY '
    'AUTOINCREMENT, scope TEXT NOT NULL, kind TEXT NOT NULL, client_id TEXT NOT NULL, text TEXT NOT NULL, '
    'job_id INTEGER, file TEXT, created TEXT NOT NULL, error TEXT)');

class SqlQueue implements QueueStore, OutboxStore {
  SqlQueue(this.db, this.scope);
  final Database db;
  final String scope;

  static QAction _row(Map<String, Object?> r) => QAction(
        id: r['id'] as int,
        kind: r['kind'] as String,
        path: r['path'] as String,
        body: (jsonDecode(r['body'] as String) as Map).cast<String, dynamic>(),
        created: r['created'] as String,
        group: r['grp'] as String,
        error: r['error'] as String?,
      );

  @override
  Future<void> add(QAction a) => db.insert('actions', {
        'scope': scope,
        'kind': a.kind,
        'path': a.path,
        'body': jsonEncode(a.body),
        'created': a.created,
        'grp': a.group,
      });

  @override
  Future<List<QAction>> waiting() async =>
      (await db.query('actions', where: 'scope=? AND error IS NULL', whereArgs: [scope], orderBy: 'id')).map(_row).toList();

  @override
  Future<List<QAction>> rejected() async =>
      (await db.query('actions', where: 'scope=? AND error IS NOT NULL', whereArgs: [scope], orderBy: 'id'))
          .map(_row)
          .toList();

  @override
  Future<void> remove(int id) => db.delete('actions', where: 'id=?', whereArgs: [id]);

  @override
  Future<void> reject(int id, String why) => db.update('actions', {'error': why}, where: 'id=?', whereArgs: [id]);

  @override
  Future<void> rejectGroup(String group, String why) => db.update('actions', {'error': why},
      where: 'scope=? AND grp=? AND error IS NULL', whereArgs: [scope, group]);

  @override
  Future<void> clearRejected() => db.delete('actions', where: 'scope=? AND error IS NOT NULL', whereArgs: [scope]);

  @override
  Future<void> addPosition(Pos x) => db.insert('positions', {
        'scope': scope,
        'at': x.at,
        'lat': x.lat,
        'lon': x.lon,
        'acc': x.acc,
        'speed': x.speed,
        'battery': x.battery,
      });

  @override
  Future<List<Pos>> positions(int limit) async =>
      (await db.query('positions', where: 'scope=?', whereArgs: [scope], orderBy: 'id', limit: limit))
          .map((r) => Pos(
                id: r['id'] as int,
                at: r['at'] as String,
                lat: (r['lat'] as num).toDouble(),
                lon: (r['lon'] as num).toDouble(),
                acc: (r['acc'] as num?)?.toDouble(),
                speed: (r['speed'] as num?)?.toDouble(),
                battery: r['battery'] as int?,
              ))
          .toList();

  @override
  Future<void> removePositions(List<int> ids) async {
    if (ids.isEmpty) return;
    await db.delete('positions', where: 'id IN (${List.filled(ids.length, '?').join(',')})', whereArgs: ids);
  }

  @override
  Future<int> positionCount() async =>
      Sqflite.firstIntValue(await db.rawQuery('SELECT COUNT(*) FROM positions WHERE scope=?', [scope])) ?? 0;

  // ---- messaggi e foto per la sala
  static OutItem _out(Map<String, Object?> r) => OutItem(
        id: r['id'] as int,
        kind: r['kind'] as String,
        clientId: r['client_id'] as String,
        text: r['text'] as String,
        jobId: r['job_id'] as int?,
        file: r['file'] as String?,
        created: r['created'] as String,
        error: r['error'] as String?,
      );

  @override
  Future<void> addOut(OutItem m) => db.insert('outbox', {
        'scope': scope,
        'kind': m.kind,
        'client_id': m.clientId,
        'text': m.text,
        'job_id': m.jobId,
        'file': m.file,
        'created': m.created,
      });

  @override
  Future<List<OutItem>> outWaiting() async =>
      (await db.query('outbox', where: 'scope=? AND error IS NULL', whereArgs: [scope], orderBy: 'id')).map(_out).toList();

  @override
  Future<List<OutItem>> outRejected() async =>
      (await db.query('outbox', where: 'scope=? AND error IS NOT NULL', whereArgs: [scope], orderBy: 'id'))
          .map(_out)
          .toList();

  @override
  Future<void> outRemove(int id) => db.delete('outbox', where: 'id=?', whereArgs: [id]);

  @override
  Future<void> outReject(int id, String why) => db.update('outbox', {'error': why}, where: 'id=?', whereArgs: [id]);

  @override
  Future<void> outClearRejected() => db.delete('outbox', where: 'scope=? AND error IS NOT NULL', whereArgs: [scope]);

  // ---- valori salvati (ultimo stato letto, ecc.)
  Future<String?> get(String k) async {
    final r = await db.query('kv', columns: ['v'], where: 'scope=? AND k=?', whereArgs: [scope, k]);
    return r.isEmpty ? null : r.first['v'] as String;
  }

  Future<void> put(String k, String v) =>
      db.insert('kv', {'scope': scope, 'k': k, 'v': v}, conflictAlgorithm: ConflictAlgorithm.replace);

  Future<Map<String, dynamic>?> lastState() async {
    final s = await get('state');
    if (s == null) return null;
    try {
      return (jsonDecode(s) as Map).cast<String, dynamic>();
    } on FormatException {
      return null;
    }
  }

  Future<void> saveState(Map<String, dynamic> state) => put('state', jsonEncode(state));
}
