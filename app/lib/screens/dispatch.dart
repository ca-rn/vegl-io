// Interventi sul posto di un allarme: chi è stato mandato, a che punto è, e l'invio di una guardia.
import 'package:flutter/material.dart';

import '../centrale.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart';
import 'guards.dart';
import 'loader.dart';

/// Stato di un intervento in parole, con il colore.
(String, Color) dispatchState(Map<String, dynamic> d) {
  if (d['ended_at'] != null) return ('Concluso', C.ok);
  if (d['arrived_at'] != null) return ('Sul posto', C.warn);
  if (d['guard_id'] != null && d['accepted_at'] == null) return ('Non ancora accettato', C.alarm);
  return ('In viaggio', C.accent);
}

class DispatchCard extends StatelessWidget {
  const DispatchCard({super.key, required this.d, required this.canAct, required this.onArrive, required this.onEnd});
  final Map<String, dynamic> d;
  final bool canAct;
  final VoidCallback onArrive;
  final VoidCallback onEnd;

  @override
  Widget build(BuildContext context) {
    final (state, col) = dispatchState(d);
    final app = d['guard_id'] != null;
    final report = '${d['report'] ?? ''}'.trim();
    Widget step(String label, Object? at, [String by = '']) {
      final t = when(at);
      return Padding(
        padding: const EdgeInsets.only(top: 3),
        child: Row(children: [
          Icon(t == null ? Icons.radio_button_unchecked : Icons.check_circle, size: 16, color: t == null ? C.muted : col),
          const SizedBox(width: 8),
          Expanded(
            child: Text(t == null ? label : '$label alle ${hm(t)}${by.isNotEmpty ? ' ($by)' : ''}',
                style: TextStyle(color: t == null ? C.muted : C.text)),
          ),
        ]),
      );
    }

    return Container(
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 10),
      padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
      decoration: BoxDecoration(
        color: C.panel,
        border: Border(left: BorderSide(color: col, width: 4)),
        borderRadius: BorderRadius.circular(6),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text('${d['patrol']}', style: Theme.of(context).textTheme.titleMedium)),
          Pill(state, col),
        ]),
        Text(app ? 'Guardia con l\'app: vede l\'intervento sul telefono' : 'Pattuglia senza app: i passi li segna la sala',
            style: const TextStyle(color: C.muted, fontSize: 12.5)),
        const SizedBox(height: 4),
        step('Mandata', d['sent_at'], '${d['sent_by'] ?? ''}'),
        if (app) step('Accettato dalla guardia', d['accepted_at']),
        step('Arrivata sul posto', d['arrived_at']),
        step('Concluso', d['ended_at'], '${d['ended_by'] ?? ''}'),
        if (report.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 6), child: SelectableText('Rapporto: $report')),
        if (canAct && d['ended_at'] == null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Wrap(spacing: 8, runSpacing: 8, children: [
              if (d['arrived_at'] == null)
                OutlinedButton.icon(onPressed: onArrive, icon: const Icon(Icons.place_outlined), label: const Text('Segna arrivata')),
              OutlinedButton.icon(
                  onPressed: onEnd,
                  icon: const Icon(Icons.assignment_turned_in_outlined),
                  label: Text(app ? 'Concludi al posto della guardia' : 'Concludi con il rapporto')),
            ]),
          ),
      ]),
    );
  }
}

/// Scelta di chi mandare: una guardia con l'app (dalla lista) o una pattuglia scritta a mano.
/// Restituisce il corpo della richiesta di invio, o null se si annulla.
Future<Map<String, dynamic>?> pickDispatch(BuildContext context, Centrale c) {
  return showModalBottomSheet<Map<String, dynamic>>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (ctx) => _Picker(centrale: c),
  );
}

class _Picker extends StatefulWidget {
  const _Picker({required this.centrale});
  final Centrale centrale;
  @override
  State<_Picker> createState() => _PickerState();
}

class _PickerState extends State<_Picker> {
  final patrol = TextEditingController();
  List<Map<String, dynamic>>? guards;
  String? note;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (!widget.centrale.can('guards.manage')) {
      setState(() {
        guards = [];
        note = 'Il tuo gruppo non vede l\'elenco delle guardie: scrivi chi mandi.';
      });
      return;
    }
    try {
      final d = (await widget.centrale.api!.send('GET', '/api/guards') as Map).cast<String, dynamic>();
      final on = rows(d['guards']).where((g) => g['shift'] != null).toList();
      // prima le libere, poi chi è in giro, poi chi ha già un intervento
      int rank(Map<String, dynamic> g) => rows(g['jobs']).isNotEmpty ? 2 : (g['run'] != null ? 1 : 0);
      on.sort((a, b) => rank(a).compareTo(rank(b)));
      if (!mounted) return;
      setState(() {
        guards = on;
        note = on.isEmpty ? 'Nessuna guardia in servizio con l\'app in questo momento.' : null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        guards = [];
        note = errorText(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final g = guards;
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(context).height * .8),
        child: ListView(shrinkWrap: true, children: [
          const Padding(
            padding: EdgeInsets.fromLTRB(18, 0, 18, 8),
            child: Text('Chi mandi sul posto?', style: TextStyle(color: C.ink, fontSize: 18, fontWeight: FontWeight.w600)),
          ),
          if (g == null) const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          if (note != null) Padding(padding: const EdgeInsets.fromLTRB(18, 4, 18, 8), child: Text(note!, style: const TextStyle(color: C.muted))),
          for (final x in g ?? const <Map<String, dynamic>>[])
            Builder(builder: (_) {
              final (text, col) = guardStatus(x);
              return ListTile(
                leading: Icon(Icons.badge_outlined, color: col),
                title: Text('${x['name']}'),
                subtitle: Text(
                    '$text${x['connected'] == true ? '' : ' · app non collegata adesso: riceverà l\'intervento appena torna in rete'}'),
                trailing: const Icon(Icons.send_outlined),
                onTap: () => Navigator.pop(context, {'guard_id': x['id'], 'name': x['name']}),
              );
            }),
          const Divider(),
          const Padding(
            padding: EdgeInsets.fromLTRB(18, 8, 18, 0),
            child: Text('Oppure una pattuglia senza app', style: TextStyle(color: C.muted)),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 4, 18, 18),
            child: Row(children: [
              Expanded(
                child: TextField(
                  controller: patrol,
                  decoration: const InputDecoration(labelText: 'Nome, sigla o targa'),
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) => _sendPatrol(),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(onPressed: _sendPatrol, child: const Text('Manda')),
            ]),
          ),
        ]),
      ),
    );
  }

  void _sendPatrol() {
    final t = patrol.text.trim();
    if (t.isEmpty) return;
    Navigator.pop(context, {'patrol': t, 'name': t});
  }
}
