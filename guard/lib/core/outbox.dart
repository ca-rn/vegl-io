// Messaggi e foto per la sala: una coda separata da quella delle azioni, così una foto lenta da
// mandare non ferma mai la posizione né il resto. Puro Dart.
//
// Regole:
//  - ogni messaggio o foto ha un identificativo scelto dal telefono: se arriva due volte (rete che
//    cade a metà, app e servizio che mandano insieme) la centrale lo tiene una volta sola;
//  - rete assente o centrale occupata: ci si ferma e si riprova dopo;
//  - sessione scaduta (401) o permesso negato (403): ci si ferma, la coda resta;
//  - rifiutato (400, 404, 409, 413, 415, 422): va tra i «non mandati», con il motivo, e si continua;
//  - foto mandata: il file sul telefono si cancella.
import 'package:veglio_core/api.dart';

import 'queue.dart';

class OutItem {
  OutItem({
    this.id = 0,
    required this.kind,
    required this.clientId,
    required this.text,
    this.jobId,
    this.file,
    required this.created,
    this.error,
  });

  final int id;
  final String kind; // 'chat' o 'photo'
  final String clientId;
  final String text; // messaggio, o nota della foto
  final int? jobId; // intervento a cui si riferisce (obbligatorio per le foto)
  final String? file; // foto salvata sul telefono
  final String created;
  final String? error;

  bool get isPhoto => kind == 'photo';

  OutItem copyWith({int? id, String? error}) => OutItem(
      id: id ?? this.id,
      kind: kind,
      clientId: clientId,
      text: text,
      jobId: jobId,
      file: file,
      created: created,
      error: error ?? this.error);

  static OutItem chat(String text, {int? jobId}) =>
      OutItem(kind: 'chat', clientId: newClientId(), text: text.trim(), jobId: jobId, created: nowIso());

  static OutItem photo(int jobId, String file, {String note = ''}) =>
      OutItem(kind: 'photo', clientId: newClientId(), text: note.trim(), jobId: jobId, file: file, created: nowIso());
}

abstract class OutboxStore {
  Future<void> addOut(OutItem m);
  Future<List<OutItem>> outWaiting();
  Future<List<OutItem>> outRejected();
  Future<void> outRemove(int id);
  Future<void> outReject(int id, String why);
  Future<void> outClearRejected();
}

class MemoryOutbox implements OutboxStore {
  final items = <OutItem>[];
  var _next = 1;

  @override
  Future<void> addOut(OutItem m) async => items.add(m.copyWith(id: _next++));
  @override
  Future<List<OutItem>> outWaiting() async => items.where((m) => m.error == null).toList();
  @override
  Future<List<OutItem>> outRejected() async => items.where((m) => m.error != null).toList();
  @override
  Future<void> outRemove(int id) async => items.removeWhere((m) => m.id == id);
  @override
  Future<void> outReject(int id, String why) async {
    final i = items.indexWhere((m) => m.id == id);
    if (i >= 0) items[i] = items[i].copyWith(error: why);
  }

  @override
  Future<void> outClearRejected() async => items.removeWhere((m) => m.error != null);
}

enum OutState { done, offline, needLogin, blocked }

class OutReport {
  OutReport(this.state, {this.message = '', this.sent = 0, this.rejected = 0});
  final OutState state;
  final String message;
  final int sent, rejected;
}

const _outReject = {400, 404, 409, 413, 415, 422};

/// Tipo della foto dai primi byte (la centrale accetta solo JPEG e PNG).
String? photoType(List<int> b) {
  if (b.length > 3 && b[0] == 0xFF && b[1] == 0xD8 && b[2] == 0xFF) return 'image/jpeg';
  if (b.length > 8 && b[0] == 0x89 && b[1] == 0x50 && b[2] == 0x4E && b[3] == 0x47) return 'image/png';
  return null;
}

/// [read] legge il file di una foto (null se non c'è più), [delete] lo cancella dopo l'invio.
Future<OutReport> flushOutbox(Api api, OutboxStore store,
    {required Future<List<int>?> Function(String path) read, required Future<void> Function(String path) delete}) async {
  var sent = 0, rejected = 0;
  OutReport stop(OutState s, String m) => OutReport(s, message: m, sent: sent, rejected: rejected);

  for (final m in await store.outWaiting()) {
    try {
      if (m.isPhoto) {
        final bytes = m.file == null ? null : await read(m.file!);
        final type = bytes == null ? null : photoType(bytes);
        if (bytes == null || type == null || m.jobId == null) {
          // già mandata dall'altra parte dell'app (schermata o servizio in turno): niente errore
          if (!(await store.outWaiting()).any((x) => x.id == m.id)) continue;
          await store.outReject(m.id, 'La foto non è più sul telefono');
          rejected++;
          continue;
        }
        final r = await api.sendBytes('/api/guard/jobs/${m.jobId}/photo', bytes, type,
            query: {'client_id': m.clientId, 'at': m.created, if (m.text.isNotEmpty) 'note': m.text});
        if (r is! Map) return stop(OutState.offline, 'Risposta non valida dalla centrale');
        await store.outRemove(m.id);
        try {
          await delete(m.file!);
        } catch (_) {
          // il file resta: non è un problema, la foto è già alla centrale
        }
      } else {
        final r = await api.send('POST', '/api/guard/chat',
            body: {'client_id': m.clientId, 'text': m.text, 'at': m.created, if (m.jobId != null) 'dispatch_id': m.jobId});
        if (r is! Map) return stop(OutState.offline, 'Risposta non valida dalla centrale');
        await store.outRemove(m.id);
      }
      sent++;
    } on SessionEnded catch (e) {
      return stop(OutState.needLogin, e.message);
    } on ApiError catch (e) {
      if (e.status == 401) return stop(OutState.needLogin, e.message);
      if (e.status == 403) return stop(OutState.blocked, e.message);
      if (_outReject.contains(e.status)) {
        await store.outReject(m.id, e.message);
        rejected++;
        continue;
      }
      return stop(OutState.offline, e.message);
    } catch (e) {
      return stop(OutState.offline, '$e');
    }
  }
  return stop(OutState.done, '');
}
