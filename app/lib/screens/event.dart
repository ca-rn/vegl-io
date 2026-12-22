import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../centrale.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart';
import 'dispatch.dart';
import 'loader.dart';
import 'plant.dart';

class EventScreen extends StatefulWidget {
  const EventScreen({super.key, required this.centrale, required this.event});
  final Centrale centrale;
  final AlarmEvent event;

  @override
  State<EventScreen> createState() => _EventScreenState();
}

class _EventScreenState extends State<EventScreen> {
  late AlarmEvent e = widget.event;
  Map<String, dynamic>? customer;
  List<Map<String, dynamic>> notes = [];
  List<AlarmEvent> recent = [];
  List<Map<String, dynamic>> dispatches = [];
  List<Map<String, dynamic>> media = [];
  String? error;
  bool busy = false;
  StreamSubscription<String>? _changes;

  Centrale get c => widget.centrale;

  @override
  void initState() {
    super.initState();
    c.addListener(_follow);
    // la guardia accetta, arriva o conclude dal telefono: la scheda si aggiorna da sola
    _changes = c.changes.where((t) => t == 'dispatch').listen((_) => _load());
    _load();
  }

  @override
  void dispose() {
    c.removeListener(_follow);
    _changes?.cancel();
    super.dispose();
  }

  /// Segue gli aggiornamenti in tempo reale (presa in carico o chiusura da un collega).
  void _follow() {
    final fresh = c.events.where((x) => x.id == e.id).firstOrNull ?? c.pending.where((x) => x.id == e.id).firstOrNull;
    if (fresh != null && mounted) setState(() => e = fresh);
  }

  Future<void> _load() async {
    try {
      final d = await c.api!.eventDetail(e.id);
      if (!mounted) return;
      setState(() {
        e = AlarmEvent((d['event'] as Map).cast<String, dynamic>());
        customer = (d['customer'] as Map?)?.cast<String, dynamic>();
        notes = ((d['notes'] as List?) ?? const []).whereType<Map>().map((m) => m.cast<String, dynamic>()).toList();
        recent = ((d['recent'] as List?) ?? const [])
            .whereType<Map>()
            .map((m) => AlarmEvent(m.cast<String, dynamic>()))
            .where((x) => x.id != e.id)
            .toList();
        dispatches = rows(d['dispatches']);
        media = rows(d['media']);
        error = null;
      });
    } on SessionEnded {
      if (mounted) Navigator.of(context).pop();
    } catch (err) {
      if (mounted) setState(() => error = '$err');
    }
  }

  Future<void> _do(Future<void> Function() action, {bool pop = false}) async {
    setState(() => busy = true);
    try {
      await action();
      if (pop && mounted) {
        Navigator.of(context).pop();
        return;
      }
      await _load();
    } on SessionEnded {
      if (mounted) Navigator.of(context).pop();
    } catch (err) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$err')));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<String?> _ask(String title, String label) {
    final t = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: TextField(controller: t, autofocus: true, maxLines: 4, minLines: 2,
            decoration: InputDecoration(labelText: label)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Annulla')),
          FilledButton(onPressed: () => Navigator.pop(ctx, t.text.trim()), child: const Text('Salva')),
        ],
      ),
    );
  }

  Future<void> _close() async {
    String? outcome;
    final note = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, set) => AlertDialog(
          title: const Text('Chiudi l\'allarme'),
          content: SizedBox(
            width: 420,
            child: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Esito', style: TextStyle(color: C.muted)),
                RadioGroup<String>(
                  groupValue: outcome,
                  onChanged: (v) => set(() => outcome = v),
                  child: Column(children: [
                    for (final o in outcomes.entries)
                      RadioListTile<String>(value: o.key, title: Text(o.value), dense: true),
                  ]),
                ),
                const SizedBox(height: 8),
                TextField(controller: note, maxLines: 3, minLines: 1,
                    decoration: const InputDecoration(labelText: 'Nota (facoltativa)')),
              ]),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annulla')),
            FilledButton(
                onPressed: outcome == null ? null : () => Navigator.pop(ctx, true),
                child: const Text('Chiudi l\'allarme')),
          ],
        ),
      ),
    );
    if (ok == true && outcome != null) {
      await _do(() => c.close(e, outcome!, note.text.trim()), pop: true);
    }
  }

  Future<void> _send() async {
    final choice = await pickDispatch(context, c);
    if (choice == null || !mounted) return;
    final name = choice.remove('name');
    await _do(() async {
      await c.api!.send('POST', '/api/events/${e.id}/dispatch', body: choice);
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Mandato: $name')));
    });
  }

  Future<void> _arrive(Map<String, dynamic> d) =>
      _do(() => c.api!.send('POST', '/api/dispatches/${d['id']}/arrive'));

  Future<void> _endDispatch(Map<String, dynamic> d) async {
    final t = await _ask('Concludi l\'intervento', 'Rapporto: cosa ha trovato e fatto la pattuglia');
    if (t == null) return;
    await _do(() => c.api!.send('POST', '/api/dispatches/${d['id']}/end', body: {'report': t}));
  }

  @override
  Widget build(BuildContext context) {
    final col = C.forCategory(e.category);
    final canHandle = c.me?.can('events.handle') ?? false;
    final cu = customer;
    String f(String k) => cu == null ? '' : '${cu[k] ?? ''}'.trim();

    final canDispatch = c.can('dispatch');
    final address = cu == null ? '' : [f('address'), f('city')].where((s) => s.isNotEmpty).join(', ');
    final contacts = contactLines(cu);

    return Scaffold(
      appBar: AppBar(title: Text(e.site), actions: [
        if (c.can('customers.view') || c.can('events.view'))
          IconButton(
            tooltip: 'Scheda dell\'impianto',
            icon: const Icon(Icons.home_work_outlined),
            onPressed: () => Navigator.of(context)
                .push(MaterialPageRoute(builder: (_) => PlantScreen(centrale: c, account: e.account))),
          ),
      ]),
      body: ListView(padding: const EdgeInsets.only(bottom: 24), children: [
        Container(
          color: col.withValues(alpha: .14),
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(e.categoryText, style: TextStyle(color: col, fontWeight: FontWeight.w700, fontSize: 15)),
            const SizedBox(height: 4),
            Text(e.description, style: const TextStyle(color: C.ink, fontSize: 21, fontWeight: FontWeight.w600)),
            if (e.whereText.isNotEmpty) ...[const SizedBox(height: 4), Text(e.whereText)],
            const SizedBox(height: 6),
            Text('Ricevuto ${hm(e.receivedAt)} · impianto ${e.account}', style: const TextStyle(color: C.muted)),
            const SizedBox(height: 6),
            Text(
              e.pending
                  ? (e.takenBy.isEmpty ? 'Nessuno l\'ha ancora preso in carico' : 'In carico a ${e.takenBy}')
                  : e.acked
                      ? 'Chiuso da ${e.ackedBy}${e.outcome.isNotEmpty ? ' · ${outcomes[e.outcome] ?? e.outcome}' : ''}'
                      : 'Evento informativo',
              style: TextStyle(color: e.pending && e.takenBy.isEmpty ? col : C.text, fontWeight: FontWeight.w600),
            ),
          ]),
        ),
        if (error != null)
          Padding(padding: const EdgeInsets.all(16), child: Text(error!, style: const TextStyle(color: C.alarm))),
        if (canHandle && e.pending)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 14, 16, 4),
            child: Wrap(spacing: 10, runSpacing: 10, children: [
              if (e.takenBy.isEmpty)
                FilledButton.icon(
                    onPressed: busy ? null : () => _do(() => c.take(e)),
                    icon: const Icon(Icons.pan_tool_alt_outlined),
                    label: const Text('Prendi in carico')),
              OutlinedButton.icon(
                  onPressed: busy
                      ? null
                      : () async {
                          final t = await _ask('Nota sull\'allarme', 'Cosa hai fatto o verificato');
                          if (t != null && t.isNotEmpty) await _do(() => c.note(e, t));
                        },
                  icon: const Icon(Icons.edit_note),
                  label: const Text('Aggiungi nota')),
              FilledButton.icon(
                  style: FilledButton.styleFrom(backgroundColor: C.ok, foregroundColor: const Color(0xFF06231A)),
                  onPressed: busy ? null : _close,
                  icon: const Icon(Icons.check),
                  label: const Text('Chiudi con esito')),
            ]),
          ),
        if (dispatches.isNotEmpty || canDispatch)
          Section('Intervento sul posto',
              trailing: canDispatch
                  ? TextButton.icon(
                      onPressed: busy ? null : _send,
                      icon: const Icon(Icons.local_police_outlined),
                      label: Text(dispatches.any((d) => d['ended_at'] == null) ? 'Manda un\'altra' : 'Manda una guardia'))
                  : null),
        if (dispatches.isEmpty && canDispatch)
          const Padding(
            padding: EdgeInsets.fromLTRB(18, 0, 18, 8),
            child: Text('Nessuno mandato sul posto per questo allarme.', style: TextStyle(color: C.muted)),
          ),
        for (final d in dispatches)
          DispatchCard(
              d: d,
              canAct: canDispatch && !busy,
              onArrive: () => _arrive(d),
              onEnd: () => _endDispatch(d)),
        if (cu != null) ...[
          const _Section('Cliente e contatti'),
          _Line(Icons.person_outline, f('name')),
          if (address.isNotEmpty)
            ListTile(
              dense: true,
              contentPadding: const EdgeInsets.fromLTRB(18, 0, 6, 0),
              leading: const Icon(Icons.place_outlined, color: C.muted, size: 20),
              title: Text(address),
              trailing: IconButton(
                  tooltip: 'Apri sulla mappa',
                  icon: const Icon(Icons.map_outlined, color: C.accent),
                  onPressed: () => openLink(context, mapUri(query: address))),
            ),
          if (f('phone').isNotEmpty) PhoneLine('Telefono del cliente', f('phone')),
          ...contacts,
          if (contacts.isEmpty) _Line(Icons.contacts_outlined, f('contacts'), selectable: true),
          if (f('keyword').isNotEmpty) _Line(Icons.key_outlined, 'Parola d\'ordine: ${f('keyword')}', selectable: true),
          if (f('procedure').isNotEmpty) ...[
            const _Section('Cosa fare (procedura)'),
            Padding(
                padding: const EdgeInsets.symmetric(horizontal: 18),
                child: SelectableText(f('procedure'), style: const TextStyle(color: C.ink, height: 1.45))),
          ],
          if (f('notes').isNotEmpty) ...[
            const _Section('Note sul cliente'),
            Padding(padding: const EdgeInsets.symmetric(horizontal: 18), child: SelectableText(f('notes'))),
          ],
        ],
        if (media.isNotEmpty) ...[
          const _Section('Immagini arrivate con l\'allarme'),
          SizedBox(
            height: 180,
            child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 16), children: [
              for (final m in media.where((m) => '${m['mime']}'.startsWith('image/')))
                Padding(
                  padding: const EdgeInsets.only(right: 10),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(6),
                    child: Image.network(c.api!.url('${m['url']}').toString(),
                        headers: c.api!.headers,
                        fit: BoxFit.cover,
                        width: 240,
                        errorBuilder: (_, _, _) => const SizedBox(
                            width: 240, child: Center(child: Text('Immagine non disponibile', style: TextStyle(color: C.muted))))),
                  ),
                ),
            ]),
          ),
        ],
        if (notes.isNotEmpty) ...[
          const _Section('Diario dell\'allarme'),
          for (final n in notes)
            Padding(
              padding: const EdgeInsets.fromLTRB(18, 0, 18, 10),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${n['user'] ?? ''} · ${hm(DateTime.tryParse('${n['at']}')?.toLocal())}',
                    style: const TextStyle(color: C.muted, fontSize: 12.5)),
                Text('${n['text'] ?? ''}'),
              ]),
            ),
        ],
        if (recent.isNotEmpty) ...[
          const _Section('Ultimi eventi dell\'impianto'),
          for (final r in recent.take(10))
            Padding(
              padding: const EdgeInsets.fromLTRB(18, 0, 18, 6),
              child: Row(children: [
                SizedBox(width: 92, child: Text(hm(r.receivedAt), style: const TextStyle(color: C.muted))),
                Expanded(
                  child: Text.rich(TextSpan(children: [
                    TextSpan(text: r.categoryText, style: TextStyle(color: C.forCategory(r.category))),
                    TextSpan(text: '  ${r.description}${r.whereText.isNotEmpty ? ' · ${r.whereText}' : ''}'),
                  ])),
                ),
              ]),
            ),
        ],
        if (!canHandle)
          const Padding(
            padding: EdgeInsets.all(18),
            child: Text('Il tuo gruppo può solo vedere gli allarmi.', style: TextStyle(color: C.muted)),
          ),
      ]),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section(this.title);
  final String title;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(18, 22, 18, 8),
        child: Text(title, style: const TextStyle(color: C.accent, fontWeight: FontWeight.w600, fontSize: 15)),
      );
}

class _Line extends StatelessWidget {
  const _Line(this.icon, this.text, {this.selectable = false});
  final IconData icon;
  final String text;
  final bool selectable;
  @override
  Widget build(BuildContext context) {
    if (text.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.fromLTRB(18, 0, 18, 8),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 18, color: C.muted),
        const SizedBox(width: 10),
        Expanded(child: selectable ? SelectableText(text) : Text(text)),
      ]),
    );
  }
}
