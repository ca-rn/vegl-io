// Stato dell'app mostrato dalle schermate: utente, allarmi, eventi, impianti e collegamento.
import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'alerts.dart';
import 'api.dart';
import 'background.dart';
import 'desktop.dart';
import 'live.dart';
import 'models.dart';
import 'session.dart';

class Centrale extends ChangeNotifier {
  Api? api;
  Me? me;
  Saved? saved;
  bool loading = true;
  LinkState link = LinkState.connecting;
  String linkDetail = '';
  String? sessionMessage;

  final Map<int, AlarmEvent> _events = {};
  final Map<int, AlarmEvent> _pending = {};
  List<Plant> plants = [];

  /// Nuovo allarme arrivato con l'app aperta (la schermata lo evidenzia).
  final _incoming = StreamController<AlarmEvent>.broadcast();
  Stream<AlarmEvent> get incoming => _incoming.stream;

  /// Cambi in tempo reale che non sono allarmi (guardie, interventi, giri, stato della centrale):
  /// le schermate aperte su quei dati si ricaricano.
  final _changes = StreamController<String>.broadcast();
  Stream<String> get changes => _changes.stream;

  /// Chat con le guardie: messaggi in tempo reale e non letti per guardia.
  final _chat = StreamController<Map<String, dynamic>>.broadcast();
  Stream<Map<String, dynamic>> get chat => _chat.stream;
  Map<int, int> chatUnread = {};
  /// Guardia di cui è aperta la chat (niente avviso per i suoi messaggi).
  int? openChatGuard;
  int get chatUnreadTotal => chatUnread.values.fold(0, (a, b) => a + b);

  /// Posizioni delle guardie: arrivano ogni pochi secondi e si applicano dove servono, senza
  /// rileggere tutto l'elenco.
  final _guardPos = StreamController<Map<String, dynamic>>.broadcast();
  Stream<Map<String, dynamic>> get guardPos => _guardPos.stream;

  Future<void> loadChatUnread() async {
    final a = api;
    if (a == null || !can('guards.manage')) return;
    try {
      final d = await a.send('GET', '/api/guards');
      if (d is! Map) return;
      chatUnread = {
        for (final g in (d['guards'] as List? ?? const []).whereType<Map>())
          if (g['id'] is int && (g['unread'] as num? ?? 0) > 0) g['id'] as int: (g['unread'] as num).toInt(),
      };
      notifyListeners();
    } catch (_) {
      // si riprova al prossimo aggiornamento
    }
  }
  static const _changeTypes = {
    'dispatch', 'guards', 'chat', 'round_run', 'node', 'incident', 'presence', 'notices',
    'journal', 'journal_deleted', 'accounts', 'reload',
  };

  LiveLink? _live;
  AlarmWatch? _watch;

  /// Su Android suona il servizio in background; altrove l'app stessa.
  bool get notifyHere => !Platform.isAndroid;

  List<AlarmEvent> get events => _events.values.toList()..sort((a, b) => b.id.compareTo(a.id));
  List<AlarmEvent> get pending {
    final l = _pending.values.where((e) => e.pending).toList();
    l.sort((a, b) {
      final p = _prio(a).compareTo(_prio(b));
      return p != 0 ? p : b.id.compareTo(a.id);
    });
    return l;
  }

  static int _prio(AlarmEvent e) =>
      const {'fire': 1, 'panic': 1, 'alarm': 2, 'tamper': 3, 'schedule': 3, 'fault': 4}[e.category] ?? 9;

  bool get signedIn => me != null;
  bool can(String perm) => me?.can(perm) ?? false;

  Future<void> boot() async {
    saved = await SessionStore.load();
    if (saved?.cookie != null) {
      api = SessionStore.apiFor(saved!);
      try {
        me = await api!.me();
        await _afterLogin();
      } on SessionEnded catch (e) {
        await _ended(e.message);
      } catch (_) {
        // centrale non raggiungibile adesso: si entra lo stesso e il collegamento riprova da solo
        me = Me({'username': saved!.username, 'perms': const <String>[]});
        await _afterLogin(refreshMe: true);
      }
    }
    loading = false;
    notifyListeners();
  }

  /// Primo passo: indirizzo, nome e password. Se serve, poi [confirmCode].
  Future<LoginStep> login(String server, String username, String password) async {
    final base = normalizeServer(server);
    final a = Api(base, agent: SessionStore.agent);
    final step = await a.login(username.trim(), password);
    api = a;
    saved = Saved(base, null, username.trim());
    if (step.me != null) await _signedIn(step.me!);
    return step;
  }

  Future<void> confirmCode(String ticket, String code) async {
    final step = await api!.loginCode(ticket, code.replaceAll(' ', ''));
    await _signedIn(step.me!);
  }

  Future<void> _signedIn(Me m) async {
    me = m;
    sessionMessage = null;
    await SessionStore.save(saved!.server, api!.cookie, saved!.username);
    saved = Saved(saved!.server, api!.cookie, saved!.username);
    await _afterLogin();
    notifyListeners();
  }

  Future<void> _afterLogin({bool refreshMe = false}) async {
    await Alerts.instance.init();
    if (notifyHere) _watch = AlarmWatch(Alerts.instance);
    try {
      await Alerts.instance.askPermission();
      await AndroidService.askPermissions();
      await AndroidService.start();
    } catch (e) {
      debugPrint('servizio in background non avviato: $e');
    }
    await _live?.stop();
    _live = LiveLink(api!, onMessage: _onMessage, onState: _onState, onCatchUp: (p) async {
      _setPending(p);
      if (refreshMe) {
        me = await api!.me();
        refreshMe = false;
      }
      await _watch?.catchUp(p);
      unawaited(refresh(quiet: true));
    })
      ..start();
  }

  Future<void> logout() async {
    await _live?.stop();
    _live = null;
    _offlineTimer?.cancel();
    _offlineTimer = null;
    await AndroidService.stop();
    try {
      await api?.logout();
    } catch (_) {}
    await SessionStore.forgetCookie();
    me = null;
    _events.clear();
    _pending.clear();
    plants = [];
    notifyListeners();
  }

  Future<void> _ended(String msg) async {
    await _live?.stop();
    _live = null;
    await SessionStore.forgetCookie();
    me = null;
    sessionMessage = msg;
    notifyListeners();
  }

  void retry() => _live?.retryNow();

  Future<void> refresh({bool quiet = false}) async {
    final a = api;
    if (a == null) return;
    try {
      final results = await Future.wait([a.events(limit: 200), a.events(pendingOnly: true, limit: 500), a.plants()]);
      _events
        ..clear()
        ..addEntries((results[0] as List<AlarmEvent>).map((e) => MapEntry(e.id, e)));
      _setPending(results[1] as List<AlarmEvent>);
      plants = results[2] as List<Plant>;
      notifyListeners();
      unawaited(loadChatUnread());
    } on SessionEnded catch (e) {
      await _ended(e.message);
    } catch (e) {
      if (!quiet) rethrow;
    }
  }

  void _setPending(List<AlarmEvent> list) {
    _pending
      ..clear()
      ..addEntries(list.where((e) => e.pending).map((e) => MapEntry(e.id, e)));
    notifyListeners();
  }

  void _onState(LinkState s, String detail) {
    link = s;
    linkDetail = detail;
    if (notifyHere) _watchLink(s);
    if (s == LinkState.ended) {
      unawaited(_ended(detail));
      return;
    }
    notifyListeners();
  }

  // PC e Mac: la finestra può essere nascosta vicino all'orologio, quindi un collegamento perso
  // o una sessione finita vanno segnalati con un avviso del sistema, non solo nella finestra.
  // (Su Android lo fa il servizio in background.)
  static const offlineAlertAfter = Duration(minutes: 3);
  Timer? _offlineTimer;
  bool _offlineWarned = false;

  void _watchLink(LinkState s) {
    switch (s) {
      case LinkState.online:
        _offlineTimer?.cancel();
        _offlineTimer = null;
        if (_offlineWarned) unawaited(Alerts.instance.clearProblem());
        _offlineWarned = false;
      case LinkState.offline:
        _offlineTimer ??= Timer(offlineAlertAfter, () {
          if (link != LinkState.offline) return;
          _offlineWarned = true;
          unawaited(Alerts.instance.problem('Vegl-IO NON riceve gli allarmi',
              'Collegamento con la centrale perso da ${offlineAlertAfter.inMinutes} minuti. Riprovo da solo.'));
        });
      case LinkState.ended:
        _offlineTimer?.cancel();
        _offlineTimer = null;
        unawaited(Alerts.instance.problem('Vegl-IO NON riceve gli allarmi', 'Sessione terminata: accedi di nuovo.'));
        unawaited(Desktop.instance.bringToFront());
      case LinkState.connecting:
        break;
    }
  }

  void _onMessage(Map<String, dynamic> m) {
    if (_changeTypes.contains(m['type'])) _changes.add('${m['type']}');
    switch (m['type']) {
      case 'event':
        final e = AlarmEvent((m['event'] as Map).cast<String, dynamic>());
        _events[e.id] = e;
        if (e.pending) {
          final isNew = !_pending.containsKey(e.id);
          _pending[e.id] = e;
          if (isNew) _incoming.add(e);
        }
      case 'update':
        for (final r in (m['events'] as List? ?? const []).whereType<Map>()) {
          final e = AlarmEvent(r.cast<String, dynamic>());
          if (_events.containsKey(e.id)) _events[e.id] = e;
          if (e.pending) {
            _pending[e.id] = e;
          } else {
            _pending.remove(e.id);
          }
        }
      case 'accounts':
        plants = (m['accounts'] as List? ?? const [])
            .whereType<Map>()
            .map((r) => Plant(r.cast<String, dynamic>()))
            .toList();
      case 'reload':
        unawaited(refresh(quiet: true));
      case 'guard_pos':
        _guardPos.add(m);
        return;
      case 'chat':
        final gid = m['guard_id'];
        if (gid is! int) return;
        final msg = m['message'];
        if (m['read'] == 'sala') chatUnread.remove(gid);
        if (msg is Map && msg['from_guard'] == true) chatUnread[gid] = (chatUnread[gid] ?? 0) + 1;
        _chat.add(m);
      default:
        return;
    }
    _watch?.handle(m);
    notifyListeners();
  }

  // ---- azioni sull'allarme (il server rimanda l'aggiornamento in tempo reale)
  Future<void> take(AlarmEvent e) => _guard(() => api!.take(e.id));
  Future<void> note(AlarmEvent e, String text) => _guard(() => api!.note(e.id, text));
  Future<void> close(AlarmEvent e, String outcome, String note) async {
    await _guard(() => api!.closeEvent(e.id, outcome, note));
    _pending.remove(e.id);
    await Alerts.instance.cancelEvent(e.id);
    notifyListeners();
  }

  Future<T> _guard<T>(Future<T> Function() f) async {
    try {
      return await f();
    } on SessionEnded catch (e) {
      await _ended(e.message);
      rethrow;
    }
  }

  @override
  void dispose() {
    _live?.stop();
    _incoming.close();
    _changes.close();
    _chat.close();
    _guardPos.close();
    super.dispose();
  }
}
