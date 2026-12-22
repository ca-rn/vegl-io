// Dati della centrale come li manda il server (stessi nomi dei campi JSON).
// Nessuna dipendenza da Flutter: lo usa anche il servizio Android in background.

const attention = {'alarm', 'fire', 'panic', 'tamper', 'schedule', 'fault'};

const categoryLabel = {
  'alarm': 'Allarme',
  'fire': 'Incendio/Gas',
  'panic': 'Panico',
  'tamper': 'Manomissione',
  'schedule': 'Fuori orario',
  'fault': 'Guasto',
  'restore': 'Ripristino',
  'arm': 'Inserimento',
  'disarm': 'Disinserimento',
  'test': 'Test',
  'info': 'Info',
};

/// Esiti di chiusura (senza "bulk", che è solo per la chiusura in blocco).
const outcomes = {
  'false': 'Falso allarme',
  'real': 'Allarme reale – intervento',
  'user_error': "Errore dell'utente",
  'technical': 'Guasto tecnico',
  'test': 'Prova / test',
  'verified_ok': 'Verificato, nessun problema',
  'other': 'Altro',
};

const stateLabel = {'online': 'In linea', 'offline': 'Non in linea', 'never': 'Mai collegata'};
const armLabel = {'armed': 'Inserito', 'partial': 'Inserito parziale', 'disarmed': 'Disinserito'};

String _s(Object? v) => v == null ? '' : '$v';
int _i(Object? v) => v is int ? v : int.tryParse('$v') ?? 0;

class AlarmEvent {
  AlarmEvent(this.raw);
  final Map<String, dynamic> raw;

  int get id => _i(raw['id']);
  String get account => _s(raw['account']);
  String get site => _s(raw['site']).isEmpty ? 'Impianto $account' : _s(raw['site']);
  String get category => _s(raw['category']);
  String get categoryText => categoryLabel[category] ?? category;
  String get description => _s(raw['description']);
  String get zone => _s(raw['zone']);
  String get zoneName => _s(raw['zone_name']);
  String get area => _s(raw['area']);
  String get areaName => _s(raw['area_name']);
  String get user => _s(raw['user']);
  String get text => _s(raw['text']);
  String get takenBy => _s(raw['taken_by']);
  String get ackedBy => _s(raw['acked_by']);
  String get outcome => _s(raw['outcome']);
  bool get acked => raw['acked_at'] != null;
  bool get inTest => _i(raw['in_test']) != 0;
  DateTime? get receivedAt => DateTime.tryParse(_s(raw['received_at']))?.toLocal();

  /// Allarme ancora da gestire: è quello che fa suonare il telefono.
  bool get pending => attention.contains(category) && !acked && !inTest;

  String get whereText {
    final parts = <String>[];
    if (zone.isNotEmpty) parts.add('Zona $zone${zoneName.isNotEmpty ? ' $zoneName' : ''}');
    if (area.isNotEmpty) parts.add('Partizione $area${areaName.isNotEmpty ? ' $areaName' : ''}');
    if (user.isNotEmpty) parts.add('Utente $user');
    return parts.join(' · ');
  }
}

class Plant {
  Plant(this.raw);
  final Map<String, dynamic> raw;

  String get account => _s(raw['account']);
  String get name => _s(raw['name']).isEmpty ? 'Impianto $account' : _s(raw['name']);
  String get state => _s(raw['state']);
  String get stateText => stateLabel[state] ?? state;
  String get arm => _s(raw['arm_state']);
  String get armText => armLabel[arm] ?? 'Stato non noto';
  int get unacked => _i(raw['unacked']);
  bool get inTest => raw['in_test'] == true;
  DateTime? get lastSeen => DateTime.tryParse(_s(raw['last_seen']))?.toLocal();
  List<Map<String, dynamic>> get partitions =>
      ((raw['partitions'] as List?) ?? const []).whereType<Map>().map((m) => m.cast<String, dynamic>()).toList();
}

class Me {
  Me(this.raw);
  final Map<String, dynamic> raw;

  String get username => _s(raw['username']);
  String get fullName => _s(raw['full_name']).isEmpty ? username : _s(raw['full_name']);
  Set<String> get perms => ((raw['perms'] as List?) ?? const []).map((e) => '$e').toSet();
  bool can(String perm) => perms.contains(perm);
}

String ago(DateTime? t) {
  if (t == null) return '–';
  final d = DateTime.now().difference(t);
  if (d.inSeconds < 60) return 'adesso';
  if (d.inMinutes < 60) return '${d.inMinutes} min fa';
  if (d.inHours < 24) return '${d.inHours} h fa';
  return '${d.inDays} g fa';
}

String hm(DateTime? t) {
  if (t == null) return '';
  String two(int n) => n.toString().padLeft(2, '0');
  final now = DateTime.now();
  final sameDay = t.year == now.year && t.month == now.month && t.day == now.day;
  return sameDay ? '${two(t.hour)}:${two(t.minute)}' : '${two(t.day)}/${two(t.month)} ${two(t.hour)}:${two(t.minute)}';
}
