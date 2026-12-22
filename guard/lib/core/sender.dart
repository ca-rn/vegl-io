// Manda alla centrale la coda delle azioni e poi le posizioni. Puro Dart.
//
// Regole:
//  - azioni una alla volta, nell'ordine in cui sono state fatte;
//  - rete assente, centrale lenta o occupata (0, 408, 429, 5xx): ci si ferma e si riprova dopo;
//  - sessione scaduta (401): ci si ferma finché la guardia non rifà l'accesso, la coda resta;
//  - permesso negato (403): ci si ferma e si mostra il motivo;
//  - richiesta rifiutata (400, 404, 409, 422): l'azione va tra le «non accettate» e si continua;
//    se è rifiutato l'inizio di un giro, va con lui tutto il giro;
//  - le posizioni partono solo a coda vuota: la centrale scarta quelle fuori da un servizio
//    che non conosce ancora (l'inizio servizio potrebbe essere ancora in coda).
import 'package:veglio_core/api.dart';

import 'queue.dart';

enum FlushState { done, offline, needLogin, blocked }

class FlushReport {
  FlushReport(this.state, {this.message = '', this.sent = 0, this.rejected = 0, this.positions = 0});
  final FlushState state;
  final String message;
  final int sent, rejected, positions;

  @override
  String toString() => '$state $message (mandate $sent, rifiutate $rejected, posizioni $positions)';
}

const _rejectStatus = {400, 404, 409, 422};
const positionBatch = 500; // la centrale ne legge al massimo 500 per volta

Future<FlushReport> flushQueue(Api api, QueueStore q) async {
  var sent = 0, rejected = 0, positions = 0;
  FlushReport stop(FlushState s, String m) =>
      FlushReport(s, message: m, sent: sent, rejected: rejected, positions: positions);

  Future<FlushReport?> handle(Object e, {QAction? a}) async {
    if (e is SessionEnded) return stop(FlushState.needLogin, e.message);
    if (e is ApiError) {
      if (e.status == 401) return stop(FlushState.needLogin, e.message);
      if (e.status == 403) return stop(FlushState.blocked, e.message);
      if (a != null && _rejectStatus.contains(e.status)) {
        if (a.kind == 'run_start') {
          await q.rejectGroup(a.group, 'Giro non accettato dalla centrale: ${e.message}');
        } else {
          await q.reject(a.id, e.message);
        }
        rejected++;
        return null;
      }
      return stop(FlushState.offline, e.message);
    }
    return stop(FlushState.offline, '$e');
  }

  while (true) {
    final list = await q.waiting();
    if (list.isEmpty) break;
    final a = list.first;
    try {
      final r = await api.send(a.method, a.path, body: a.body);
      // solo una risposta vera conferma l'azione (un proxy o una pagina d'errore non valgono)
      if (r is! Map) return stop(FlushState.offline, 'Risposta non valida dalla centrale');
      await q.remove(a.id);
      sent++;
    } catch (e) {
      final s = await handle(e, a: a);
      if (s != null) return s;
    }
  }

  while (true) {
    final pts = await q.positions(positionBatch);
    if (pts.isEmpty) break;
    try {
      final r = await api.send('POST', '/api/guard/positions', body: {'points': pts.map((p) => p.toJson()).toList()});
      if (r is! Map) return stop(FlushState.offline, 'Risposta non valida dalla centrale');
      await q.removePositions(pts.map((p) => p.id).toList());
      positions += pts.length;
    } catch (e) {
      if (e is ApiError && _rejectStatus.contains(e.status)) {
        // posizioni non valide: si scartano, altrimenti bloccherebbero tutte le altre
        await q.removePositions(pts.map((p) => p.id).toList());
        continue;
      }
      final s = await handle(e);
      if (s != null) return s;
    }
  }
  return stop(FlushState.done, '');
}
