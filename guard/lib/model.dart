// Stato dell'app mostrato dalle schermate. Ogni azione della guardia va prima nella coda sul
// telefono (così vale anche senza rete) e poi parte verso la centrale.
import 'dart:async';
import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter_foreground_task/flutter_foreground_task.dart';
import 'package:geolocator/geolocator.dart';
import 'package:image_picker/image_picker.dart';
import 'package:veglio_core/api.dart';
import 'package:veglio_core/models.dart';

import 'core/outbox.dart';
import 'core/queue.dart';
import 'core/sender.dart';
import 'core/view.dart';
import 'db.dart';
import 'notify.dart';
import 'photos.dart';
import 'service.dart';
import 'session.dart';

class Guard extends ChangeNotifier {
  Saved? saved;
  Api? api;
  SqlQueue? _q;
  GuardView? view;
  bool loading = true;
  bool serviceOn = false;

  /// Messaggio per la schermata di accesso (sessione scaduta, utente non abilitato…).
  String? loginMessage;

  /// Problema da mostrare in alto (centrale troppo vecchia, servizio non partito…).
  String? problem;

  /// Ultimo aggiornamento riuscito dalla centrale.
  DateTime? updatedAt;
  bool offline = false;
  Timer? _timer;
  bool _syncing = false;

  bool get signedIn => saved?.cookie != null && _q != null;

  Future<void> boot() async {
    loading = true;
    notifyListeners();
    saved = await SessionStore.load();
    final s = saved;
    if (s == null || s.cookie == null) {
      loading = false;
      notifyListeners();
      return;
    }
    api = s.api();
    _q = SqlQueue(await openDb(), s.scope);
    await _rebuild(await _q!.lastState());
    serviceOn = await ShiftService.running;
    loading = false;
    notifyListeners();
    FlutterForegroundTask.addTaskDataCallback(_fromService);
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 20), (_) => unawaited(sync()));
    await sync(refresh: true);
    unawaited(flushOut());
    unawaited(_recoverPhoto());
    // il servizio era attivo ma il telefono è stato riavviato o l'app chiusa a forza
    if (view?.onDuty == true && !serviceOn) {
      problem = 'Il servizio sul telefono è fermo: la posizione non viene mandata. Tocca «Riprendi».';
      notifyListeners();
    }
  }

  void _fromService(Object data) {
    if (data == msgState) unawaited(_reload());
  }

  Future<void> _reload() async {
    final q = _q;
    if (q == null) return;
    await _rebuild(await q.lastState());
  }

  Future<void> _rebuild(Map<String, dynamic>? state) async {
    final q = _q;
    if (q == null) return;
    view = GuardView.build(state ?? const {}, await q.waiting(), await q.rejected());
    await _rebuildChat();
    notifyListeners();
  }

  /// Manda la coda (o lo chiede al servizio, se è attivo) e rilegge lo stato.
  Future<void> sync({bool refresh = false}) async {
    final q = _q, a = api;
    if (q == null || a == null || _syncing) return;
    _syncing = true;
    try {
      serviceOn = await ShiftService.running;
      if (serviceOn) {
        ShiftService.send(refresh ? msgRefresh : msgFlush);
        await _reload();
        return;
      }
      unawaited(flushOut());
      final rep = await flushQueue(a, q);
      if (rep.state == FlushState.needLogin) return await _sessionEnded(rep.message);
      if (rep.state == FlushState.blocked) problem = rep.message;
      offline = rep.state == FlushState.offline;
      if (rep.state == FlushState.done) await _refresh();
      await _reload();
    } finally {
      _syncing = false;
    }
  }

  Future<void> _refresh() async {
    try {
      final s = await api!.send('GET', '/api/guard/state');
      if (s is! Map) throw const ApiError('Risposta non valida dalla centrale');
      final state = s.cast<String, dynamic>();
      final v = state['api'];
      if (v is! int || v < guardApi) {
        problem = 'La centrale va aggiornata: questa app richiede una versione più recente.';
        return;
      }
      await _q!.saveState(state);
      updatedAt = DateTime.now();
      offline = false;
      if (problem != null && problem!.startsWith('La centrale')) problem = null;
    } on SessionEnded catch (e) {
      await _sessionEnded(e.message);
    } on ApiError catch (e) {
      if (e.status == 401) return _sessionEnded(e.message);
      if (e.status == 404) {
        problem = 'La centrale va aggiornata: non ha ancora la parte per le guardie.';
      } else if (e.status == 403) {
        problem = 'Questo utente non è abilitato come guardia: chiedi alla centrale di metterlo nel gruppo Guardie.';
      } else {
        offline = true;
      }
    }
  }

  Future<void> _sessionEnded(String msg) async {
    await SessionStore.forgetCookie();
    saved = await SessionStore.load();
    loginMessage = '$msg. Quello che hai fatto resta sul telefono e parte appena accedi.';
    notifyListeners();
  }

  // ---- accesso
  Future<LoginStep> login(String server, String username, String password) async {
    final a = Api(normalizeServer(server), agent: agent);
    final step = await a.login(username.trim(), password);
    if (step.me != null) await _signedIn(a, step.me!);
    if (step.needCode) api = a;
    return step;
  }

  Future<void> confirmCode(String ticket, String code) async {
    final a = api!;
    final step = await a.loginCode(ticket, code.trim());
    await _signedIn(a, step.me!);
  }

  Future<void> _signedIn(Api a, Me me) async {
    if (!me.can('guard')) {
      try {
        await a.logout();
      } catch (_) {}
      throw const ApiError('Questo utente non è abilitato come guardia: chiedi alla centrale di metterlo nel gruppo Guardie.');
    }
    await SessionStore.save(a.base, a.cookie, me.username);
    loginMessage = null;
    problem = null;
    await boot();
    if (serviceOn) ShiftService.send(msgReload); // il servizio riprende a mandare con la nuova sessione
  }

  /// Uscita: solo fuori servizio e con la coda vuota (altrimenti si perderebbe quello che non è partito).
  Future<void> logout() async {
    try {
      await api?.logout();
    } catch (_) {}
    await SessionStore.forgetCookie();
    _timer?.cancel();
    FlutterForegroundTask.removeTaskDataCallback(_fromService);
    saved = await SessionStore.load();
    _q = null;
    view = null;
    _chatSeen.clear();
    chat = const [];
    notifyListeners();
  }

  // ---- azioni
  Future<void> _do(QAction a) async {
    await _q!.add(a);
    await _reload();
    unawaited(sync());
  }

  /// Controlla posizione e permessi. Restituisce il problema da mostrare, o null.
  Future<String?> _locationReady() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      return 'La posizione del telefono è spenta: attivala dalle impostazioni rapide e riprova.';
    }
    var p = await Geolocator.checkPermission();
    if (p == LocationPermission.denied) p = await Geolocator.requestPermission();
    if (p == LocationPermission.deniedForever) {
      return Platform.isIOS
          ? 'Il permesso della posizione è negato: apri Impostazioni → Vegl-IO Guardie → Posizione e scegli '
              '«Sempre» (o almeno «Mentre usi l\'app»).'
          : 'Il permesso della posizione è negato: apri Impostazioni → App → Vegl-IO Guardie → Autorizzazioni '
              '→ Posizione e scegli «Consenti solo mentre l\'app è in uso».';
    }
    // su iPhone con «Sempre» la posizione continua anche se l'app viene chiusa dal sistema
    if (Platform.isIOS && p == LocationPermission.whileInUse) {
      p = await Geolocator.requestPermission();
      if (p == LocationPermission.denied || p == LocationPermission.deniedForever) p = LocationPermission.whileInUse;
    }
    if (p != LocationPermission.whileInUse && p != LocationPermission.always) {
      return 'Senza il permesso della posizione non si può iniziare il servizio.';
    }
    return null;
  }

  Future<String?> startShift() async {
    final err = await _locationReady();
    if (err != null) return err;
    await Notify.instance.askPermission();
    if (Platform.isAndroid && !await FlutterForegroundTask.isIgnoringBatteryOptimizations) {
      await FlutterForegroundTask.requestIgnoreBatteryOptimization();
    }
    if (view?.onDuty != true) await _do(Actions.shiftStart(Platform.isIOS ? 'iPhone' : 'Android'));
    return _startService();
  }

  /// Riprende il servizio sul telefono (dopo un riavvio o una chiusura forzata).
  Future<String?> resume() async {
    final err = await _locationReady();
    if (err != null) return err;
    return _startService();
  }

  Future<String?> _startService() async {
    final err = await ShiftService.start();
    serviceOn = await ShiftService.running;
    problem = err;
    if (err == null && serviceOn) problem = null;
    notifyListeners();
    return err;
  }

  Future<void> endShift() async {
    await _do(Actions.shiftEnd());
    if (await ShiftService.running) ShiftService.send(msgEnd);
  }

  Future<void> accept(Job j) => _do(Actions.accept(j.id));

  /// Arrivo sul posto: la posizione si manda solo se è fresca e precisa (la centrale la usa
  /// anche come posizione dell'impianto, se non l'aveva).
  Future<void> arrive(Job j) async {
    double? lat, lon;
    try {
      final p = await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 15)));
      if (p.accuracy <= 50 && DateTime.now().difference(p.timestamp).inSeconds <= 60) {
        lat = p.latitude;
        lon = p.longitude;
      }
    } catch (_) {
      // senza posizione l'arrivo vale lo stesso
    }
    await _do(Actions.arrive(j.id, lat: lat, lon: lon));
  }

  Future<void> endJob(Job j, String report, {String? signature}) =>
      _do(Actions.jobEnd(j.id, report.trim(), signature: signature));

  Future<void> askSupport(Job j, String note) => _do(Actions.jobSupport(j.id, note.trim()));

  Future<String?> startRound(Round r) async {
    final v = view;
    if (v == null) return null;
    if (v.run != null) return 'Hai già un giro in corso: finiscilo prima di iniziarne un altro.';
    if (!v.onDuty) return 'Inizia il servizio prima del giro.';
    await _do(Actions.runStart(r.id, newClientId()));
    return null;
  }

  /// Lettura di un QR durante il giro. Restituisce (riuscita, messaggio).
  Future<(bool, String)> scan(String code) async {
    final v = view, run = view?.run;
    if (v == null || run == null) return (false, 'Nessun giro in corso.');
    final round = v.roundById(run.roundId);
    final point = round?.pointFor(code);
    if (point == null) return (false, 'Questo QR non è un punto del giro «${run.roundName}».');
    if (run.donePoints.contains(point.id)) return (false, 'Punto «${point.name}» già fatto in questo giro.');
    Position? p;
    try {
      p = await Geolocator.getLastKnownPosition();
    } catch (_) {
      p = null;
    }
    await _do(Actions.scan(run.key, code.trim(), point.id,
        lat: p?.latitude, lon: p?.longitude, acc: p?.accuracy));
    return (true, 'Punto «${point.name}» fatto');
  }

  Future<void> endRun(String note) async {
    final run = view?.run;
    if (run == null) return;
    await _do(Actions.runEnd(run.key, note.trim()));
  }

  // ---- chat con la sala e foto dal posto
  /// Messaggi da mostrare: quelli della centrale più quelli ancora sul telefono.
  List<ChatMsg> chat = const [];
  final _chatSeen = <int, Map<String, dynamic>>{};
  int _chatUnread = 0;
  bool _outBusy = false;
  int get chatUnread => _chatUnread;
  int get chatRejected => chat.where((m) => m.error != null).length;

  /// Intervento a cui legare una foto: quello sul posto, altrimenti quello accettato più recente.
  Job? get photoJob {
    final open = view?.openJobs ?? const <Job>[];
    return open.where((j) => j.arrivedAt != null).firstOrNull ?? open.where((j) => j.acceptedAt != null).firstOrNull;
  }

  Future<void> _rebuildChat() async {
    final q = _q, v = view;
    if (q == null || v == null) return;
    for (final m in v.chat) {
      final id = m['id'];
      if (id is int) _chatSeen[id] = m;
    }
    _chatUnread = v.chatUnread;
    String site(int? jobId) => v.jobs.where((j) => j.id == jobId).firstOrNull?.placeName ?? '';
    ChatMsg local(OutItem o, {String? error}) => ChatMsg({
          'from_guard': true,
          'text': o.text,
          'at': o.created,
          'file': o.file ?? '',
          'site': site(o.jobId),
        }, pending: error == null, error: error);
    chat = mergeChat(_chatSeen.values.toList(), [
      for (final o in await q.outRejected()) local(o, error: o.error),
      for (final o in await q.outWaiting()) local(o),
    ]);
  }

  /// Rilegge la chat dalla centrale (all'apertura e, finché è aperta, ogni pochi secondi).
  Future<void> loadChat() async {
    final a = api;
    if (a == null) return;
    try {
      final r = await a.send('GET', '/api/guard/chat');
      if (r is! Map) return;
      for (final m in (r['messages'] as List? ?? const []).whereType<Map>()) {
        final id = m['id'];
        if (id is int) _chatSeen[id] = m.cast<String, dynamic>();
      }
      final unread = r['unread'];
      await _rebuildChat();
      if (unread is int) _setUnread(unread);
      notifyListeners();
    } catch (e) {
      debugPrint('chat non letta: $e');
    }
  }

  void _setUnread(int n) {
    _chatUnread = n;
    try {
      view?.state['chat_unread'] = n; // fino al prossimo aggiornamento dalla centrale
    } catch (_) {
      // stato vuoto (non ancora letto dalla centrale)
    }
  }

  /// La guardia ha aperto i suoi turni: la sala vede «visto».
  Future<void> rotaSeen() async {
    final ids = [for (final r in view?.rota ?? const <RotaShift>[]) if (!r.seen) r.id];
    if (ids.isEmpty) return;
    try {
      await api?.send('POST', '/api/guard/rota/seen', body: {'ids': ids});
      final now = DateTime.now().toUtc().toIso8601String();
      for (final r in view?.rota ?? const <RotaShift>[]) {
        r.raw['seen_at'] ??= now;
      }
      unawaited(Notify.instance.clearRota());
      notifyListeners();
    } catch (_) {
      // senza rete: si riprova alla prossima apertura
    }
  }

  /// La guardia ha letto i messaggi della sala.
  Future<void> readChat() async {
    unawaited(Notify.instance.clearChat());
    if (_chatUnread == 0) return;
    _setUnread(0);
    notifyListeners();
    try {
      await api?.send('POST', '/api/guard/chat/read');
    } catch (_) {
      // alla prossima apertura si riprova
    }
  }

  Future<void> sendChat(String text, {int? jobId}) async {
    final t = text.trim();
    if (t.isEmpty || _q == null) return;
    await _q!.addOut(OutItem.chat(t, jobId: jobId));
    await _rebuildChat();
    notifyListeners();
    unawaited(flushOut());
  }

  /// Foto appena scattata: si tiene sul telefono e parte appena possibile.
  Future<void> sendPhoto(Job j, String path, String note) async {
    final q = _q;
    if (q == null) return;
    final kept = await keepPhoto(path);
    await q.addOut(OutItem.photo(j.id, kept, note: note));
    await _rebuildChat();
    notifyListeners();
    unawaited(flushOut());
  }

  /// Ricorda per quale intervento si sta scattando la foto: se Android chiude l'app mentre la
  /// fotocamera è aperta, al rientro la foto si recupera e va comunque a quell'intervento.
  Future<void> photoFor(Job? j) async => _q?.put('foto_intervento', j == null ? '' : '${j.id}');

  Future<void> _recoverPhoto() async {
    final q = _q;
    if (q == null) return;
    try {
      final lost = await ImagePicker().retrieveLostData();
      final file = lost.file ?? (lost.files?.isNotEmpty == true ? lost.files!.first : null);
      final jobId = int.tryParse(await q.get('foto_intervento') ?? '');
      final j = view?.jobs.where((x) => x.id == jobId).firstOrNull;
      if (file != null && j != null) await sendPhoto(j, file.path, '');
    } catch (e) {
      debugPrint('foto non recuperata: $e');
    }
  }

  /// Manda messaggi e foto (anche col servizio fermo). La centrale non li raddoppia se arrivano
  /// anche dal servizio.
  Future<void> flushOut() async {
    final q = _q, a = api;
    if (_outBusy || q == null || a == null) return;
    _outBusy = true;
    try {
      final rep = await flushOutbox(a, q, read: readPhoto, delete: deletePhoto);
      if (rep.state == OutState.needLogin) return await _sessionEnded(rep.message);
      if (rep.sent > 0) await loadChat();
      await _rebuildChat();
      notifyListeners();
    } finally {
      _outBusy = false;
    }
  }

  /// Toglie i messaggi e le foto che la centrale non ha accettato.
  Future<void> clearChatRejected() async {
    final q = _q;
    if (q == null) return;
    for (final o in await q.outRejected()) {
      if (o.file != null) {
        try {
          await deletePhoto(o.file!);
        } catch (_) {}
      }
    }
    await q.outClearRejected();
    await _rebuildChat();
    notifyListeners();
  }

  Future<void> clearRejected() async {
    await _q?.clearRejected();
    await _reload();
  }

  @override
  void dispose() {
    _timer?.cancel();
    FlutterForegroundTask.removeTaskDataCallback(_fromService);
    super.dispose();
  }
}
