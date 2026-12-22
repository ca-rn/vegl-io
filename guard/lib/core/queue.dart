// Coda delle azioni fatte sul telefono (anche senza rete) e delle posizioni da mandare.
// Puro Dart: la usano l'app, il servizio del turno e le prove.
import 'dart:math';

/// Un'azione della guardia da mandare alla centrale, nell'ordine in cui è stata fatta.
class QAction {
  QAction({
    this.id = 0,
    required this.kind,
    required this.path,
    required this.body,
    required this.created,
    this.group = '',
    this.error,
  });

  final int id;

  /// shift_start, shift_end, accept, arrive, job_end, run_start, scan, run_end
  final String kind;
  final String path;
  final Map<String, dynamic> body;
  final String created;

  /// Per i giri: l'identificativo del giro scelto dal telefono (tiene insieme inizio, letture e fine).
  final String group;

  /// Motivo per cui la centrale non l'ha accettata (null = ancora da mandare).
  final String? error;

  String get method => 'POST';

  QAction copyWith({int? id, String? error}) => QAction(
      id: id ?? this.id, kind: kind, path: path, body: body, created: created, group: group, error: error ?? this.error);

  /// Testo per l'elenco delle azioni non accettate.
  String get label => switch (kind) {
        'shift_start' => 'Inizio servizio',
        'shift_end' => 'Fine servizio',
        'accept' => 'Intervento accettato',
        'arrive' => 'Arrivo sul posto',
        'job_end' => 'Rapporto dell\'intervento',
        'run_start' => 'Inizio del giro',
        'scan' => 'Passaggio a un punto',
        'run_end' => 'Fine del giro',
        _ => kind,
      };
}

/// Posizione presa dal GPS durante il servizio.
class Pos {
  Pos({this.id = 0, required this.at, required this.lat, required this.lon, this.acc, this.speed, this.battery});
  final int id;
  final String at;
  final double lat, lon;
  final double? acc, speed;
  final int? battery;

  Map<String, dynamic> toJson() => {
        'at': at,
        'lat': lat,
        'lon': lon,
        if (acc != null) 'acc': acc,
        if (speed != null) 'speed': speed,
        if (battery != null) 'battery': battery,
      };
}

abstract class QueueStore {
  Future<void> add(QAction a);
  Future<List<QAction>> waiting();
  Future<List<QAction>> rejected();
  Future<void> remove(int id);
  Future<void> reject(int id, String why);

  /// Scarta un giro intero (inizio, letture e fine) quando la centrale non accetta l'inizio.
  Future<void> rejectGroup(String group, String why);
  Future<void> clearRejected();
  Future<void> addPosition(Pos p);
  Future<List<Pos>> positions(int limit);
  Future<void> removePositions(List<int> ids);
  Future<int> positionCount();
}

/// Coda in memoria: per le prove.
class MemoryQueue implements QueueStore {
  final _actions = <QAction>[];
  final _pos = <Pos>[];
  int _next = 1;

  @override
  Future<void> add(QAction a) async => _actions.add(a.copyWith(id: _next++));
  @override
  Future<List<QAction>> waiting() async => _actions.where((a) => a.error == null).toList();
  @override
  Future<List<QAction>> rejected() async => _actions.where((a) => a.error != null).toList();
  @override
  Future<void> remove(int id) async => _actions.removeWhere((a) => a.id == id);
  @override
  Future<void> reject(int id, String why) async {
    final i = _actions.indexWhere((a) => a.id == id);
    if (i >= 0) _actions[i] = _actions[i].copyWith(error: why);
  }

  @override
  Future<void> rejectGroup(String group, String why) async {
    for (var i = 0; i < _actions.length; i++) {
      if (_actions[i].group == group && _actions[i].error == null) _actions[i] = _actions[i].copyWith(error: why);
    }
  }

  @override
  Future<void> clearRejected() async => _actions.removeWhere((a) => a.error != null);
  @override
  Future<void> addPosition(Pos p) async => _pos.add(Pos(
      id: _next++, at: p.at, lat: p.lat, lon: p.lon, acc: p.acc, speed: p.speed, battery: p.battery));
  @override
  Future<List<Pos>> positions(int limit) async => _pos.take(limit).toList();
  @override
  Future<void> removePositions(List<int> ids) async => _pos.removeWhere((p) => ids.contains(p.id));
  @override
  Future<int> positionCount() async => _pos.length;
}

final _rnd = Random.secure();

/// Identificativo scelto dal telefono (UUID casuale con i trattini: mai solo cifre,
/// che la centrale leggerebbe come numero del giro).
String newClientId() {
  final b = List<int>.generate(16, (_) => _rnd.nextInt(256));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  final h = b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();
  return '${h.substring(0, 8)}-${h.substring(8, 12)}-${h.substring(12, 16)}-${h.substring(16, 20)}-${h.substring(20)}';
}

/// Ora attuale nel formato della centrale (UTC, ISO 8601).
String nowIso([DateTime? t]) => (t ?? DateTime.now()).toUtc().toIso8601String();

/// Le azioni della guardia, già pronte per la coda.
class Actions {
  static QAction shiftStart(String device, [DateTime? t]) =>
      QAction(kind: 'shift_start', path: '/api/guard/shift/start', body: {'device': device, 'at': nowIso(t)}, created: nowIso(t));

  static QAction shiftEnd([DateTime? t]) =>
      QAction(kind: 'shift_end', path: '/api/guard/shift/end', body: {'at': nowIso(t)}, created: nowIso(t));

  static QAction accept(int job, [DateTime? t]) =>
      QAction(kind: 'accept', path: '/api/guard/jobs/$job/accept', body: {'at': nowIso(t)}, created: nowIso(t), group: 'job$job');

  static QAction arrive(int job, {double? lat, double? lon, DateTime? t}) => QAction(
      kind: 'arrive',
      path: '/api/guard/jobs/$job/arrive',
      body: {'at': nowIso(t), if (lat != null && lon != null) 'lat': lat, if (lat != null && lon != null) 'lon': lon},
      created: nowIso(t),
      group: 'job$job');

  /// Fine intervento con il rapporto e, se c'è, la firma della guardia (PNG in base64).
  /// Richiesta di una macchina di supporto durante l'intervento.
  static QAction jobSupport(int job, String note, [DateTime? t]) => QAction(
      kind: 'job_support',
      path: '/api/guard/jobs/$job/support',
      body: {'at': nowIso(t), 'note': note},
      created: nowIso(t),
      group: 'job$job');

    static QAction jobEnd(int job, String report, {String? signature, DateTime? t}) => QAction(
      kind: 'job_end',
      path: '/api/guard/jobs/$job/end',
      body: {'at': nowIso(t), 'report': report, if (signature != null) 'signature': signature},
      created: nowIso(t),
      group: 'job$job');

  /// Inizio di un giro: [runId] è l'identificativo scelto dal telefono.
  static QAction runStart(int round, String runId, [DateTime? t]) => QAction(
      kind: 'run_start',
      path: '/api/guard/rounds/$round/start',
      body: {'client_id': runId, 'at': nowIso(t), 'round_id': round},
      created: nowIso(t),
      group: runId);

  /// [runKey]: identificativo del telefono o numero del giro sulla centrale.
  static QAction scan(String runKey, String code, int pointId, {double? lat, double? lon, double? acc, DateTime? t}) =>
      QAction(
          kind: 'scan',
          path: '/api/guard/runs/$runKey/scan',
          body: {
            'client_id': newClientId(),
            'code': code,
            'point_id': pointId,
            'at': nowIso(t),
            if (lat != null) 'lat': lat,
            if (lon != null) 'lon': lon,
            if (acc != null) 'acc': acc,
          },
          created: nowIso(t),
          group: runKey);

  static QAction runEnd(String runKey, String note, [DateTime? t]) => QAction(
      kind: 'run_end',
      path: '/api/guard/runs/$runKey/end',
      body: {'note': note, 'at': nowIso(t)},
      created: nowIso(t),
      group: runKey);
}
