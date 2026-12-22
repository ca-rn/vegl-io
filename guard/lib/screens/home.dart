import 'package:flutter/material.dart';
import 'package:veglio_core/models.dart' show hm;
import 'package:veglio_core/theme.dart';

import '../core/view.dart';
import '../model.dart';
import 'chat.dart';
import 'job.dart';
import 'rota.dart';
import 'run.dart';
import 'widgets.dart';

class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key, required this.g});
  final Guard g;

  @override
  Widget build(BuildContext context) {
    final v = g.view!;
    return Scaffold(
      appBar: AppBar(
        title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(v.name.isEmpty ? 'Vegl-IO Guardie' : v.name),
          if (v.centerName.isNotEmpty) Text(v.centerName, style: const TextStyle(fontSize: 12.5, color: C.muted)),
        ]),
        actions: [
          IconButton(
            tooltip: 'Chat con la centrale',
            onPressed: () => _chat(context),
            icon: Badge(
              isLabelVisible: g.chatUnread > 0,
              label: Text('${g.chatUnread}'),
              child: const Icon(Icons.chat_bubble_outline),
            ),
          ),
          PopupMenuButton<String>(
            onSelected: (x) => _menu(context, x),
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'aggiorna', child: Text('Aggiorna adesso')),
              PopupMenuItem(value: 'centrale', child: Text('Cambia centrale')),
              PopupMenuItem(value: 'esci', child: Text('Esci')),
            ],
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => g.sync(refresh: true),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 32),
          children: [
            _LinkLine(g: g),
            if (g.problem != null) Notice(text: g.problem!, color: C.warn),
            if (v.rejected.isNotEmpty)
              Notice(
                text: '${v.rejected.length} azioni non accettate dalla centrale. Tocca per vedere.',
                color: C.alarm,
                onTap: () => _rejected(context),
              ),
            if (v.rotaUnseen > 0)
              Notice(
                text: v.rotaUnseen == 1
                    ? 'La centrale ti ha mandato un turno nuovo. Tocca per vederlo.'
                    : 'La centrale ti ha mandato ${v.rotaUnseen} turni nuovi. Tocca per vederli.',
                color: C.accent,
                onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => RotaScreen(g: g))),
              ),
            _ShiftCard(g: g),
            Card(
              margin: const EdgeInsets.only(top: 10),
              child: ListTile(
                leading: Badge(
                  isLabelVisible: g.chatUnread > 0,
                  label: Text('${g.chatUnread}'),
                  child: const Icon(Icons.chat_bubble_outline, color: C.accent),
                ),
                title: const Text('Chat con la centrale'),
                subtitle: Text(g.chatUnread > 0
                    ? (g.chatUnread == 1 ? '1 messaggio nuovo' : '${g.chatUnread} messaggi nuovi')
                    : 'Scrivi alla sala o manda una foto dal posto'),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => _chat(context),
              ),
            ),
            if (v.openJobs.isNotEmpty) ...[
              const Section('Interventi'),
              for (final j in v.openJobs) _JobTile(g: g, job: j),
            ],
            if (v.run != null) ...[
              const Section('Giro in corso'),
              _RunTile(g: g, run: v.run!),
            ],
            const Section('Giri ronda'),
            if (v.rounds.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 8),
                child: Text('Nessun giro preparato dalla centrale.', style: TextStyle(color: C.muted)),
              ),
            for (final r in v.rounds) _RoundTile(g: g, round: r),
            Card(
              margin: const EdgeInsets.only(top: 22),
              child: ListTile(
                leading: Badge(
                  isLabelVisible: v.rotaUnseen > 0,
                  label: const Text('Nuovi'),
                  child: const Icon(Icons.calendar_month_outlined, color: C.accent),
                ),
                title: const Text('I miei turni'),
                subtitle: Text(nextShiftText(v.rota)),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => RotaScreen(g: g))),
              ),
            ),
          ],
        ),
      ),
    );
  }

  void _chat(BuildContext context) =>
      Navigator.push(context, MaterialPageRoute(builder: (_) => ChatScreen(g: g)));

  Future<void> _menu(BuildContext context, String x) async {
    if (x == 'aggiorna') return g.sync(refresh: true);
    final v = g.view!;
    if (v.onDuty) {
      return info(context, 'Prima di uscire finisci il servizio.');
    }
    if (v.waiting.isNotEmpty) {
      return info(context,
          'Ci sono ${v.waiting.length} azioni non ancora arrivate alla centrale. Aspetta che torni la rete prima di uscire.');
    }
    final ok = x == 'centrale'
        ? await confirm(
            context,
            'Cambiare centrale?',
            'Esci da ${g.saved?.server.host ?? 'questa centrale'}. Nella schermata di accesso scrivi l\'indirizzo '
                'della nuova centrale e il nome utente e la password che ti ha dato.',
            'Cambia')
        : await confirm(context, 'Uscire da Vegl-IO Guardie?', 'Per rientrare serviranno nome utente e password.', 'Esci');
    if (ok) await g.logout();
  }

  void _rejected(BuildContext context) {
    final v = g.view!;
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: C.panel,
      builder: (ctx) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.all(16),
          children: [
            const Text('Non accettate dalla centrale', style: TextStyle(fontSize: 18, color: C.ink)),
            const SizedBox(height: 6),
            const Text('Queste azioni non sono state registrate. Se serve, avvisa la centrale.',
                style: TextStyle(color: C.muted)),
            const SizedBox(height: 10),
            for (final a in v.rejected)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('${a.label} · ${hm(parseTime(a.created))}'),
                subtitle: Text(a.error ?? '', style: const TextStyle(color: C.alarm)),
              ),
            const SizedBox(height: 8),
            FilledButton(
              onPressed: () {
                g.clearRejected();
                Navigator.pop(ctx);
              },
              child: const Text('Ho letto, togli dall\'elenco'),
            ),
          ],
        ),
      ),
    );
  }
}

class _LinkLine extends StatelessWidget {
  const _LinkLine({required this.g});
  final Guard g;

  @override
  Widget build(BuildContext context) {
    final v = g.view!;
    final n = v.waiting.length;
    final parts = <String>[
      g.offline ? 'Senza rete' : 'Collegato',
      if (g.updatedAt != null) 'aggiornato alle ${hm(g.updatedAt)}',
      if (n > 0) '$n azioni da mandare',
    ];
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(children: [
        Icon(Icons.circle, size: 10, color: g.offline ? C.warn : C.ok),
        const SizedBox(width: 8),
        Expanded(child: Text(parts.join(' · '), style: const TextStyle(color: C.muted, fontSize: 13))),
      ]),
    );
  }
}

class _ShiftCard extends StatefulWidget {
  const _ShiftCard({required this.g});
  final Guard g;

  @override
  State<_ShiftCard> createState() => _ShiftCardState();
}

class _ShiftCardState extends State<_ShiftCard> {
  bool _busy = false;

  Future<void> _run(Future<String?> Function() f) async {
    setState(() => _busy = true);
    try {
      final err = await f();
      if (err != null && mounted) await info(context, err);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final g = widget.g, v = g.view!;
    final on = v.onDuty;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Icon(on ? Icons.shield : Icons.shield_outlined, color: on ? C.ok : C.muted, size: 28),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(on ? 'In servizio' : 'Non sei in servizio',
                    style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w600, color: C.ink)),
                Text(
                  on
                      ? 'Dalle ${hm(v.shiftStart)}${v.shiftPending ? ' · da mandare alla centrale' : ''}'
                      : 'Durante il servizio la centrale vede dove sei, ogni ${v.positionSeconds} secondi.',
                  style: const TextStyle(color: C.muted),
                ),
              ]),
            ),
          ]),
          const SizedBox(height: 14),
          if (!on)
            FilledButton.icon(
              onPressed: _busy ? null : () => _run(g.startShift),
              icon: const Icon(Icons.play_arrow),
              label: const Text('Inizia servizio'),
              style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
            )
          else ...[
            if (!g.serviceOn)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: FilledButton.icon(
                  onPressed: _busy ? null : () => _run(g.resume),
                  icon: const Icon(Icons.restart_alt),
                  label: const Text('Riprendi (la posizione non viene mandata)'),
                  style: FilledButton.styleFrom(backgroundColor: C.warn, minimumSize: const Size.fromHeight(48)),
                ),
              ),
            OutlinedButton.icon(
              onPressed: _busy ? null : () => _end(context),
              icon: const Icon(Icons.stop),
              label: const Text('Fine servizio'),
              style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(48)),
            ),
          ],
        ]),
      ),
    );
  }

  Future<void> _end(BuildContext context) async {
    final v = widget.g.view!;
    final open = v.openJobs.length;
    final notes = [
      if (v.run != null) 'Il giro «${v.run!.roundName}» verrà chiuso.',
      if (open > 0) 'Hai ancora $open interventi aperti: la centrale li vedrà ancora assegnati a te.',
      'Dopo la fine del servizio la posizione non viene più mandata.',
    ];
    if (await confirm(context, 'Finire il servizio?', notes.join('\n\n'), 'Fine servizio')) {
      await _run(() async {
        await widget.g.endShift();
        return null;
      });
    }
  }
}

class _JobTile extends StatelessWidget {
  const _JobTile({required this.g, required this.job});
  final Guard g;
  final Job job;

  @override
  Widget build(BuildContext context) {
    final color = job.acceptedAt == null ? C.alarm : job.arrivedAt == null ? C.warn : C.accent;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10), side: BorderSide(color: color, width: 1.5)),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        title: Text(job.placeName, style: const TextStyle(color: C.ink, fontWeight: FontWeight.w600)),
        subtitle: Text([job.what, job.address].where((x) => x.isNotEmpty).join('\n')),
        trailing: Pill(job.stepText, color),
        onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => JobScreen(g: g, jobId: job.id))),
      ),
    );
  }
}

class _RunTile extends StatelessWidget {
  const _RunTile({required this.g, required this.run});
  final Guard g;
  final Run run;

  @override
  Widget build(BuildContext context) {
    final total = g.view!.roundById(run.roundId)?.points.length ?? 0;
    final done = run.donePoints.length;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        leading: const Icon(Icons.route, color: C.accent),
        title: Text(run.roundName, style: const TextStyle(color: C.ink, fontWeight: FontWeight.w600)),
        subtitle: Text('Iniziato alle ${hm(run.startedAt)} · $done di $total punti'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => RunScreen(g: g))),
      ),
    );
  }
}

class _RoundTile extends StatelessWidget {
  const _RoundTile({required this.g, required this.round});
  final Guard g;
  final Round round;

  @override
  Widget build(BuildContext context) {
    final v = g.view!;
    final current = v.run?.roundId == round.id;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        title: Text(round.name, style: const TextStyle(color: C.ink)),
        subtitle: Text('${round.points.length} punti · ${round.whenText}'),
        trailing: current
            ? const Pill('In corso', C.accent)
            : TextButton(
                onPressed: v.run != null
                    ? null
                    : () async {
                        final err = await g.startRound(round);
                        if (!context.mounted) return;
                        if (err != null) return info(context, err);
                        Navigator.push(context, MaterialPageRoute(builder: (_) => RunScreen(g: g)));
                      },
                child: const Text('Inizia'),
              ),
      ),
    );
  }
}
