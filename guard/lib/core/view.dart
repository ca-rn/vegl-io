// Quello che vede la guardia: l'ultimo stato letto dalla centrale più le azioni ancora in coda
// (così un giro fatto senza rete non sparisce quando lo stato si aggiorna). Puro Dart.
import 'dart:convert';

import 'package:crypto/crypto.dart';

import 'queue.dart';

/// Versione dell'interfaccia delle guardie che questa app sa usare.
const guardApi = 4;

String _s(Object? v) => v == null ? '' : '$v';
int _i(Object? v) => v is int ? v : int.tryParse('$v') ?? 0;
double? _d(Object? v) => v is num ? v.toDouble() : double.tryParse('$v');
Map<String, dynamic> _m(Object? v) => v is Map ? v.cast<String, dynamic>() : <String, dynamic>{};
List<Map<String, dynamic>> _l(Object? v) => v is List ? v.whereType<Map>().map((e) => e.cast<String, dynamic>()).toList() : [];

DateTime? parseTime(Object? v) => DateTime.tryParse(_s(v))?.toLocal();

/// Impronta del codice di un punto, come la calcola la centrale.
String qrHash(String code) => sha256.convert(utf8.encode(code.trim())).toString();

/// Ogni quanti secondi leggere la posizione: quello deciso dalla centrale, più spesso durante un
/// intervento non ancora concluso (la sala segue la guardia mentre va sul posto).
int gpsSeconds(Map<String, dynamic>? state) {
  int pick(Object? v, int base) => v is int && v >= 3 ? v : base;
  final every = pick(state?['position_seconds'], 10);
  final job = pick(state?['position_seconds_job'], 5);
  final jobs = state?['jobs'];
  final busy = jobs is List && jobs.any((j) => j is Map && j['ended_at'] == null);
  return busy && job < every ? job : every;
}

/// Un messaggio della chat con la sala (o una foto mandata dal posto).
class ChatMsg {
  ChatMsg(this.raw, {this.pending = false, this.error});
  final Map<String, dynamic> raw;
  final bool pending; // scritto sul telefono, non ancora arrivato alla centrale
  final String? error; // non accettato dalla centrale
  int get id => _i(raw['id']);
  bool get mine => raw['from_guard'] == true;
  String get author => _s(raw['author']);
  String get text => _s(raw['text']);
  String get site => _s(raw['site']);
  String get photo => _s(raw['photo']); // indirizzo della foto sulla centrale
  String get localFile => _s(raw['file']); // foto ancora sul telefono
  bool get hasPhoto => photo.isNotEmpty || localFile.isNotEmpty;
  DateTime? get at => parseTime(raw['at']);
  bool get read => raw['read_at'] != null;
}

/// Unisce i messaggi arrivati dalla centrale (senza doppioni, in ordine) e quelli ancora in coda.
List<ChatMsg> mergeChat(List<Map<String, dynamic>> server, List<ChatMsg> waiting) {
  final byId = <int, Map<String, dynamic>>{};
  for (final m in server) {
    byId[_i(m['id'])] = m;
  }
  final ids = byId.keys.toList()..sort();
  return [for (final id in ids) ChatMsg(byId[id]!), ...waiting];
}

class Point {
  Point(this.raw);
  final Map<String, dynamic> raw;
  int get id => _i(raw['id']);
  int get position => _i(raw['position']);
  String get name => _s(raw['name']);
  String get notes => _s(raw['notes']);
  double? get lat => _d(raw['lat']);
  double? get lon => _d(raw['lon']);
  int get radius => _i(raw['radius']);
  String get hash => _s(raw['qr_hash']);
}

class Round {
  Round(this.raw);
  final Map<String, dynamic> raw;
  int get id => _i(raw['id']);
  String get name => _s(raw['name']);
  String get account => _s(raw['account']);
  String get notes => _s(raw['notes']);
  int get everyMinutes => _i(raw['every_minutes']);
  int get maxMinutes => _i(raw['max_minutes']);
  String get fromTime => _s(raw['from_time']);
  String get toTime => _s(raw['to_time']);
  String get days => _s(raw['days']);
  List<Point> get points => _l(raw['points']).map(Point.new).toList()..sort((a, b) => a.position.compareTo(b.position));

  /// Punto di questo giro corrispondente al QR letto (null se il QR non è di questo giro).
  Point? pointFor(String code) {
    final h = qrHash(code);
    for (final p in points) {
      if (p.hash == h) return p;
    }
    return null;
  }

  String get whenText {
    final e = everyMinutes;
    final parts = <String>[
      e <= 0 ? 'Quando serve' : e == 60 ? 'Ogni ora' : e % 60 == 0 ? 'Ogni ${e ~/ 60} ore' : 'Ogni $e minuti'
    ];
    if (fromTime.isNotEmpty && toTime.isNotEmpty) parts.add('dalle $fromTime alle $toTime');
    if (days.isNotEmpty && days.length < 7) {
      const names = ['', 'lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom'];
      parts.add(days.split('').map((d) => names[_i(d).clamp(0, 7)]).join(' '));
    }
    return parts.join(', ');
  }
}

class Job {
  Job(this.raw, {this.pending = false});
  final Map<String, dynamic> raw;
  final bool pending; // ci sono azioni su questo intervento non ancora arrivate alla centrale
  int get id => _i(raw['id']);
  String get site => _s(raw['site']);
  String get account => _s(raw['account']);
  DateTime? get sentAt => parseTime(raw['sent_at']);
  String get sentBy => _s(raw['sent_by']);
  DateTime? get acceptedAt => parseTime(raw['accepted_at']);
  DateTime? get arrivedAt => parseTime(raw['arrived_at']);
  DateTime? get endedAt => parseTime(raw['ended_at']);
  Map<String, dynamic> get event => _m(raw['event']);
  Map<String, dynamic> get place => _m(raw['place']);
  String get placeName => _s(place['name']).isEmpty ? site : _s(place['name']);
  String get address => [_s(place['address']), _s(place['city'])].where((x) => x.isNotEmpty).join(', ');
  double? get lat => _d(place['lat']);
  double? get lon => _d(place['lon']);
  String get procedure => _s(place['procedure']);
  String get notes => _s(place['notes']);
  List<Map<String, dynamic>> get contacts => _l(place['contacts']);

  /// Codice della chiave: la centrale lo manda solo a intervento accettato e non concluso.
  String get keyCode => _s(place['key_code']);
  DateTime? get supportAt => parseTime(raw['support_at']);
  String get supportNote => _s(raw['support_note']);
  bool get signed => raw['signed'] == true;
  String get what {
    final e = event;
    final d = _s(e['description']);
    final z = _s(e['zone']).isEmpty ? '' : 'zona ${e['zone']}${_s(e['zone_name']).isEmpty ? '' : ' ${e['zone_name']}'}';
    return [d, z].where((x) => x.isNotEmpty).join(', ');
  }

  String get category => _s(event['category']);
  String get stepText => endedAt != null
      ? 'Concluso'
      : arrivedAt != null
          ? 'Sul posto'
          : acceptedAt != null
              ? 'In viaggio'
              : 'Da accettare';
}

class Run {
  Run(this.raw, {this.pending = false});
  final Map<String, dynamic> raw;
  final bool pending;
  int get id => _i(raw['id']);
  String get clientId => _s(raw['client_id']);

  /// Come si indica il giro alla centrale: l'identificativo del telefono, altrimenti il numero.
  String get key => clientId.isNotEmpty ? clientId : '$id';
  int get roundId => _i(raw['round_id']);
  String get roundName => _s(raw['round_name']);
  DateTime? get startedAt => parseTime(raw['started_at']);
  List<Map<String, dynamic>> get scans => _l(raw['scans']);
  Set<int> get donePoints => scans.map((s) => _i(s['point_id'])).toSet();
}

/// Un turno pianificato dalla centrale e inviato alla guardia.
class RotaShift {
  RotaShift(this.raw);
  final Map<String, dynamic> raw;
  int get id => _i(raw['id']);
  DateTime? get start => parseTime(raw['start_at']);
  DateTime? get end => parseTime(raw['end_at']);
  String get place => _s(raw['place']);
  String get notes => _s(raw['notes']);
  bool get seen => raw['seen_at'] != null;
  bool nowIn(DateTime now) => start != null && end != null && !now.isBefore(start!) && now.isBefore(end!);
}

class GuardView {
  GuardView({
    required this.state,
    required this.user,
    required this.shift,
    required this.jobs,
    required this.rounds,
    required this.run,
    required this.waiting,
    required this.rejected,
  });

  final Map<String, dynamic> state;
  final Map<String, dynamic> user;
  final Map<String, dynamic>? shift;
  final List<Job> jobs;
  final List<Round> rounds;
  final Run? run;
  final List<QAction> waiting;
  final List<QAction> rejected;

  bool get onDuty => shift != null;
  bool get shiftPending => shift?['pending'] == true;
  DateTime? get shiftStart => parseTime(shift?['started_at']);
  String get name => _s(user['full_name']).isEmpty ? _s(user['username']) : _s(user['full_name']);
  int get userId => _i(user['id']);
  int get positionSeconds => gpsSeconds(state);
  List<Map<String, dynamic>> get chat => _l(state['chat']);
  int get chatUnread => _i(state['chat_unread']);
  String get centerName => _s(state['center_name']);

  /// Frasi pronte per il rapporto, decise dalla centrale.
  List<String> get reportChoices => state['report_choices'] is List
      ? (state['report_choices'] as List).map(_s).where((x) => x.trim().isNotEmpty).toList()
      : const [];

  /// I turni inviati dalla centrale, dal più vicino; quelli già finiti non si mostrano.
  List<RotaShift> get rota {
    final now = DateTime.now();
    return _l(state['rota']).map(RotaShift.new).where((r) => r.end == null || r.end!.isAfter(now)).toList()
      ..sort((a, b) => (a.start ?? now).compareTo(b.start ?? now));
  }

  int get rotaUnseen => rota.where((r) => !r.seen).length;
  List<Job> get openJobs => jobs.where((j) => j.endedAt == null).toList();
  Round? roundById(int id) => rounds.where((r) => r.id == id).firstOrNull;

  static GuardView build(Map<String, dynamic> state, List<QAction> waiting, [List<QAction> rejected = const []]) {
    Map<String, dynamic>? shift = state['shift'] is Map ? _m(state['shift']) : null;
    final jobs = {for (final j in _l(state['jobs'])) _i(j['id']): Map<String, dynamic>.of(j)};
    final pendingJobs = <int>{};
    final rounds = _l(state['rounds']).map(Round.new).toList();
    Map<String, dynamic>? run = state['run'] is Map ? Map<String, dynamic>.of(_m(state['run'])) : null;
    var runPending = false;
    bool isRun(String key) => run != null && (_s(run['client_id']) == key || '${run['id']}' == key);

    for (final a in waiting) {
      final at = a.body['at'];
      final jobId = a.group.startsWith('job') ? int.tryParse(a.group.substring(3)) : null;
      switch (a.kind) {
        case 'shift_start':
          shift ??= {'started_at': at, 'pending': true};
        case 'shift_end':
          shift = null;
          run = null; // la centrale chiude il giro a fine servizio
        case 'accept' || 'arrive' || 'job_end':
          final j = jobs[jobId];
          if (j == null) break;
          pendingJobs.add(jobId!);
          j['accepted_at'] ??= at;
          if (a.kind != 'accept') j['arrived_at'] ??= at;
          if (a.kind == 'job_end') {
            j['ended_at'] ??= at;
            j['report'] = a.body['report'];
            if (a.body['signature'] != null) j['signed'] = true;
          }
        case 'job_support':
          final j = jobs[jobId];
          if (j == null) break;
          pendingJobs.add(jobId!);
          j['support_at'] ??= at;
          j['support_note'] ??= a.body['note'];
        case 'run_start':
          if (run == null) {
            final r = rounds.where((x) => x.id == _i(a.body['round_id'])).firstOrNull;
            run = {
              'client_id': a.group,
              'round_id': r?.id ?? _i(a.body['round_id']),
              'round_name': r?.name ?? 'Giro',
              'started_at': at,
              'points': r?.points.length ?? 0,
              'scans': <Map<String, dynamic>>[],
            };
            runPending = true;
          }
        case 'scan':
          if (isRun(a.group)) {
            final scans = _l(run!['scans']);
            final pid = _i(a.body['point_id']);
            if (!scans.any((s) => _i(s['point_id']) == pid)) {
              scans.add({'point_id': pid, 'scanned_at': at, 'pending': true});
            }
            run['scans'] = scans;
            runPending = true;
          }
        case 'run_end':
          if (isRun(a.group)) run = null;
      }
    }
    return GuardView(
      state: state,
      user: _m(state['user']),
      shift: shift,
      jobs: jobs.values.map((j) => Job(j, pending: pendingJobs.contains(_i(j['id'])))).toList(),
      rounds: rounds,
      run: run == null ? null : Run(run, pending: runPending),
      waiting: waiting,
      rejected: rejected,
    );
  }
}
