import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:veglio_core/models.dart' show hm, categoryLabel;
import 'package:veglio_core/theme.dart';

import '../core/view.dart';
import '../model.dart';
import 'chat.dart';
import 'widgets.dart';

class JobScreen extends StatefulWidget {
  const JobScreen({super.key, required this.g, required this.jobId});
  final Guard g;
  final int jobId;

  @override
  State<JobScreen> createState() => _JobScreenState();
}

class _JobScreenState extends State<JobScreen> {
  bool _busy = false;

  Future<void> _act(Future<void> Function() f) async {
    setState(() => _busy = true);
    try {
      await f();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.g,
      builder: (context, _) {
        final j = widget.g.view?.jobs.where((x) => x.id == widget.jobId).firstOrNull;
        return Scaffold(
          appBar: AppBar(title: Text(j?.placeName ?? 'Intervento')),
          body: j == null
              ? const Center(child: Text('Intervento concluso o tolto dalla centrale.'))
              : _body(context, j),
        );
      },
    );
  }

  Widget _body(BuildContext context, Job j) {
    final color = C.forCategory(j.category);
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 32),
      children: [
        Row(children: [
          Pill(categoryLabel[j.category] ?? 'Intervento', color),
          const SizedBox(width: 8),
          Pill(j.stepText, j.acceptedAt == null ? C.alarm : C.accent),
        ]),
        const SizedBox(height: 12),
        if (j.what.isNotEmpty) Text(j.what, style: const TextStyle(color: C.ink, fontSize: 17)),
        if (j.address.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(j.address, style: const TextStyle(fontSize: 15)),
        ],
        const SizedBox(height: 6),
        Text('Mandato alle ${hm(j.sentAt)}${j.sentBy.isEmpty ? '' : ' da ${j.sentBy}'}',
            style: const TextStyle(color: C.muted)),
        if (j.pending)
          const Padding(
            padding: EdgeInsets.only(top: 6),
            child: Text('Senza rete: la centrale lo saprà appena torna la connessione.', style: TextStyle(color: C.warn)),
          ),
        const SizedBox(height: 18),
        _mainButton(context, j),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(
            child: OutlinedButton.icon(
              onPressed: () => _navigate(context, j),
              icon: const Icon(Icons.navigation_outlined),
              label: const Text('Portami lì'),
            ),
          ),
        ]),
        const SizedBox(height: 10),
        Row(children: [
          if (j.acceptedAt != null && j.endedAt == null) ...[
            Expanded(
              child: OutlinedButton.icon(
                onPressed: () => takePhoto(context, widget.g, j),
                icon: const Icon(Icons.photo_camera_outlined),
                label: const Text('Manda una foto'),
              ),
            ),
            const SizedBox(width: 10),
          ],
          Expanded(
            child: OutlinedButton.icon(
              onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => ChatScreen(g: widget.g))),
              icon: const Icon(Icons.chat_bubble_outline),
              label: const Text('Scrivi alla sala'),
            ),
          ),
        ]),
        if (j.contacts.isNotEmpty) ...[
          const Section('Da chiamare'),
          for (final c in j.contacts) _contact(context, c),
        ],
        if (j.procedure.isNotEmpty) ...[
          const Section('Cosa fare'),
          Text(j.procedure),
        ],
        if (j.notes.isNotEmpty) ...[
          const Section('Note sull\'impianto'),
          Text(j.notes),
        ],
      ],
    );
  }

  Widget _mainButton(BuildContext context, Job j) {
    final g = widget.g;
    final style = FilledButton.styleFrom(minimumSize: const Size.fromHeight(56), textStyle: const TextStyle(fontSize: 17));
    if (j.acceptedAt == null) {
      return FilledButton.icon(
        onPressed: _busy ? null : () => _act(() => g.accept(j)),
        icon: const Icon(Icons.check),
        label: const Text('Accetta l\'intervento'),
        style: style.copyWith(backgroundColor: const WidgetStatePropertyAll(C.alarm)),
      );
    }
    if (j.arrivedAt == null) {
      return FilledButton.icon(
        onPressed: _busy ? null : () => _act(() => g.arrive(j)),
        icon: const Icon(Icons.place),
        label: const Text('Sono arrivato'),
        style: style,
      );
    }
    return FilledButton.icon(
      onPressed: _busy
          ? null
          : () async {
              final report = await askText(context, 'Rapporto dell\'intervento',
                  'Cosa hai trovato e cosa hai fatto', 'Concludi', required: true);
              if (report == null || report.isEmpty) return;
              await _act(() => g.endJob(j, report));
              if (context.mounted) Navigator.pop(context);
            },
      icon: const Icon(Icons.assignment_turned_in),
      label: const Text('Concludi con il rapporto'),
      style: style,
    );
  }

  Widget _contact(BuildContext context, Map<String, dynamic> c) {
    final name = '${c['name'] ?? ''}'.trim();
    final phone = '${c['phone'] ?? ''}'.trim();
    final role = [c['role'], c['phone2'], c['notes']].map((x) => '${x ?? ''}'.trim()).where((x) => x.isNotEmpty).join(' · ');
    return ListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(name.isEmpty ? phone : name),
      subtitle: Text([if (name.isNotEmpty) phone, role].where((x) => x.isNotEmpty).join(' · ')),
      trailing: phone.isEmpty
          ? null
          : IconButton(
              icon: const Icon(Icons.call, color: C.ok),
              tooltip: 'Chiama',
              onPressed: () => _open(context, Uri(scheme: 'tel', path: phone.replaceAll(' ', ''))),
            ),
    );
  }

  Future<void> _navigate(BuildContext context, Job j) {
    final lat = j.lat, lon = j.lon;
    final q = lat != null && lon != null ? '$lat,$lon' : [j.placeName, j.address].join(', ');
    return _open(context, Uri.https('www.google.com', '/maps/dir/', {'api': '1', 'destination': q}));
  }

  Future<void> _open(BuildContext context, Uri u) async {
    var ok = false;
    try {
      ok = await launchUrl(u, mode: LaunchMode.externalApplication);
    } catch (_) {
      ok = false;
    }
    if (!ok && context.mounted) await info(context, 'Nessuna app del telefono può aprire questo collegamento.');
  }
}
