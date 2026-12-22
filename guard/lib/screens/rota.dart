// I miei turni: quelli pianificati e inviati dalla centrale, giorno per giorno.
import 'package:flutter/material.dart';
import 'package:veglio_core/theme.dart';

import '../core/view.dart';
import '../model.dart';
import 'widgets.dart';

const _days = ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica'];
const _months = ['gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto', 'settembre',
  'ottobre', 'novembre', 'dicembre'];

String _two(int n) => n.toString().padLeft(2, '0');
String clock(DateTime? t) => t == null ? '' : '${_two(t.hour)}:${_two(t.minute)}';

/// «Oggi», «Domani» o «giovedì 24 dicembre».
String dayLabel(DateTime t) {
  final now = DateTime.now();
  final d = DateTime(t.year, t.month, t.day).difference(DateTime(now.year, now.month, now.day)).inDays;
  if (d == 0) return 'Oggi';
  if (d == 1) return 'Domani';
  return '${_days[t.weekday - 1]} ${t.day} ${_months[t.month - 1]}';
}

/// «22:00 – 06:00 (finisce domani)» per i turni di notte.
String shiftHours(RotaShift r) {
  final s = r.start, e = r.end;
  if (s == null || e == null) return '';
  final nextDay = e.day != s.day || e.difference(s).inHours >= 24;
  return '${clock(s)} – ${clock(e)}${nextDay ? ' (finisce il giorno dopo)' : ''}';
}

/// Riga per la schermata principale: il turno in corso o il prossimo.
String nextShiftText(List<RotaShift> rota) {
  if (rota.isEmpty) return 'Nessun turno inviato dalla centrale';
  final now = DateTime.now();
  final r = rota.first;
  final place = r.place.isEmpty ? '' : ' · ${r.place}';
  if (r.nowIn(now)) return 'Adesso, fino alle ${clock(r.end)}$place';
  return 'Prossimo: ${dayLabel(r.start!).toLowerCase()} ${clock(r.start)}–${clock(r.end)}$place';
}

class RotaScreen extends StatefulWidget {
  const RotaScreen({super.key, required this.g});
  final Guard g;

  @override
  State<RotaScreen> createState() => _RotaScreenState();
}

class _RotaScreenState extends State<RotaScreen> {
  @override
  void initState() {
    super.initState();
    widget.g.rotaSeen();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.g,
      builder: (context, _) {
        final rota = widget.g.view?.rota ?? const <RotaShift>[];
        final byDay = <String, List<RotaShift>>{};
        for (final r in rota) {
          if (r.start == null) continue;
          byDay.putIfAbsent(dayLabel(r.start!), () => []).add(r);
        }
        final now = DateTime.now();
        return Scaffold(
          appBar: AppBar(title: const Text('I miei turni')),
          body: RefreshIndicator(
            onRefresh: () async {
              await widget.g.sync(refresh: true);
              await widget.g.rotaSeen();
            },
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 32),
              children: [
                if (rota.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 24),
                    child: Text(
                        'Nessun turno inviato dalla centrale per le prossime settimane. '
                        'Quando la sala li invia arriva una notifica.',
                        style: TextStyle(color: C.muted)),
                  ),
                for (final day in byDay.entries) ...[
                  Section(day.key),
                  for (final r in day.value) _ShiftTile(r: r, now: now),
                ],
                if (rota.isNotEmpty)
                  const Padding(
                    padding: EdgeInsets.only(top: 18),
                    child: Text(
                        'Il turno pianificato non avvia il servizio: all\'inizio del turno premi «Inizia servizio» '
                        'nella schermata principale.',
                        style: TextStyle(color: C.muted, fontSize: 13)),
                  ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _ShiftTile extends StatelessWidget {
  const _ShiftTile({required this.r, required this.now});
  final RotaShift r;
  final DateTime now;

  @override
  Widget build(BuildContext context) {
    final current = r.nowIn(now);
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: BorderSide(color: current ? C.ok : C.line),
      ),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(current ? Icons.radio_button_checked : Icons.schedule, size: 18, color: current ? C.ok : C.accent),
            const SizedBox(width: 8),
            Expanded(
              child: Text(shiftHours(r),
                  style: const TextStyle(color: C.ink, fontSize: 16, fontWeight: FontWeight.w600)),
            ),
            if (current) const Text('In corso', style: TextStyle(color: C.ok, fontSize: 13)),
          ]),
          if (r.place.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(r.place, style: const TextStyle(color: C.text, fontSize: 14.5)),
          ],
          if (r.notes.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(r.notes, style: const TextStyle(color: C.muted, fontSize: 13.5)),
          ],
        ]),
      ),
    );
  }
}
