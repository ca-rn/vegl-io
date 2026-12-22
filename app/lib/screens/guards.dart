// Guardie in servizio e giri ronda, aggiornati in tempo reale.
import 'dart:async';

import 'package:flutter/material.dart';

import '../centrale.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart';
import 'guard_chat.dart';
import 'loader.dart';

/// Stato di una guardia in parole, con il colore da usare.
(String, Color) guardStatus(Map<String, dynamic> g) {
  final jobs = rows(g['jobs']);
  final run = g['run'] as Map?;
  if (g['shift'] == null) return ('Fuori servizio', C.muted);
  if (jobs.isNotEmpty) {
    final j = jobs.first;
    final step = j['arrived_at'] != null
        ? 'sul posto'
        : j['accepted_at'] != null
            ? 'in viaggio'
            : 'non ha ancora accettato';
    return ('Intervento a ${j['site'] ?? j['account']}: $step', j['arrived_at'] != null ? C.warn : C.alarm);
  }
  if (run != null) return ('In giro ronda: ${run['round_name'] ?? ''} (${run['done'] ?? 0}/${run['points'] ?? 0})', C.accent);
  return ('In servizio, libera', C.ok);
}

class GuardsPage extends StatelessWidget {
  const GuardsPage({super.key, required this.centrale});
  final Centrale centrale;

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 2,
        child: Column(children: [
          const TabBar(tabs: [Tab(text: 'Guardie'), Tab(text: 'Giri ronda')]),
          Expanded(
            child: TabBarView(children: [
              _GuardList(centrale: centrale),
              _Rounds(centrale: centrale),
            ]),
          ),
        ]),
      );
}

class _GuardList extends StatefulWidget {
  const _GuardList({required this.centrale});
  final Centrale centrale;
  @override
  State<_GuardList> createState() => _GuardListState();
}

class _GuardListState extends State<_GuardList> with LiveLoad {
  @override
  Centrale get centrale => widget.centrale;
  @override
  Set<String> get topics => const {'guards', 'dispatch', 'round_run', 'reload'};

  List<Map<String, dynamic>> guards = [];
  bool positions = true;
  int every = 10;
  StreamSubscription<Map<String, dynamic>>? _pos;

  @override
  void initState() {
    super.initState();
    startLive();
    // posizione nuova: si aggiorna solo quella guardia (arrivano ogni pochi secondi)
    _pos = centrale.guardPos.listen((m) {
      final g = guards.where((x) => x['id'] == m['user_id']).firstOrNull;
      if (g == null || m['pos'] is! Map || !positions) return;
      setState(() => g['position'] = (m['pos'] as Map).cast<String, dynamic>());
    });
  }

  @override
  void dispose() {
    _pos?.cancel();
    stopLive();
    super.dispose();
  }

  @override
  Future<void> load() async {
    final d = (await centrale.api!.send('GET', '/api/guards') as Map).cast<String, dynamic>();
    guards = rows(d['guards']);
    positions = d['positions'] != false;
    every = (d['position_seconds'] as num?)?.toInt() ?? 10;
    // prima chi è al lavoro, poi chi è libero, infine chi è fuori servizio
    int rank(Map<String, dynamic> g) => g['shift'] == null ? 3 : (rows(g['jobs']).isNotEmpty ? 0 : (g['run'] != null ? 1 : 2));
    guards.sort((a, b) {
      final r = rank(a).compareTo(rank(b));
      return r != 0 ? r : '${a['name']}'.toLowerCase().compareTo('${b['name']}'.toLowerCase());
    });
  }

  @override
  Widget build(BuildContext context) {
    if (loadError != null && !loaded) return ErrorBox(loadError!, onRetry: reload);
    if (!loaded) return const Center(child: CircularProgressIndicator());
    if (guards.isEmpty) {
      return const Empty(
        icon: Icons.badge_outlined,
        title: 'Nessuna guardia',
        text: 'Le guardie sono gli utenti di un gruppo con il permesso «App delle guardie». '
            'Si creano dalla pagina web, in Gestione › Utenti.',
      );
    }
    final onDuty = guards.where((g) => g['shift'] != null).length;
    return RefreshIndicator(
      onRefresh: reload,
      child: ListView(children: [
        if (loadError != null) ErrorBox(loadError!, onRetry: reload),
        Padding(
          padding: const EdgeInsets.fromLTRB(18, 14, 18, 4),
          child: Text('$onDuty in servizio su ${guards.length}', style: const TextStyle(color: C.muted)),
        ),
        if (!positions)
          const Padding(
            padding: EdgeInsets.fromLTRB(18, 4, 18, 4),
            child: Text('Le posizioni le vede solo chi segue tutti gli impianti: il tuo gruppo ne segue solo alcuni.',
                style: TextStyle(color: C.warn, fontSize: 13)),
          ),
        for (final g in guards) _GuardTile(centrale: centrale, g: g, positions: positions, every: every),
      ]),
    );
  }
}

class _GuardTile extends StatelessWidget {
  const _GuardTile({required this.centrale, required this.g, required this.positions, required this.every});
  final Centrale centrale;
  final Map<String, dynamic> g;
  final bool positions;
  final int every;

  @override
  Widget build(BuildContext context) {
    final (text, col) = guardStatus(g);
    final pos = g['position'] as Map?;
    final at = when(pos?['at']);
    final onDuty = g['shift'] != null;
    final stale = onDuty && at != null && DateTime.now().difference(at).inSeconds > every * 4 + 60;
    final connected = g['connected'] == true;
    final lat = numOf(pos?['lat']), lon = numOf(pos?['lon']);
    final battery = (pos?['battery'] as num?)?.toInt();
    final acc = (pos?['acc'] as num?)?.round();

    String where;
    if (!positions) {
      where = '';
    } else if (pos == null) {
      where = onDuty ? 'Nessuna posizione ricevuta in questo servizio' : '';
    } else {
      where = [
        'Posizione ${ago(at)}',
        if (acc != null) '±$acc m',
        if (battery != null) 'batteria $battery%',
      ].join(' · ');
    }

    return Container(
      decoration: BoxDecoration(border: Border(left: BorderSide(color: col, width: 4), bottom: const BorderSide(color: C.line))),
      padding: const EdgeInsets.fromLTRB(14, 10, 6, 10),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Flexible(child: Text('${g['name'] ?? g['username']}', style: Theme.of(context).textTheme.titleMedium)),
              const SizedBox(width: 8),
              if (onDuty) Pill(connected ? 'App collegata' : 'App non collegata', connected ? C.ok : C.warn),
            ]),
            const SizedBox(height: 3),
            Text(text, style: TextStyle(color: col, fontWeight: FontWeight.w600)),
            if (onDuty)
              Text('In servizio dalle ${hm(when((g['shift'] as Map)['started_at']))}',
                  style: const TextStyle(color: C.muted, fontSize: 12.5)),
            if (where.isNotEmpty)
              Text(where, style: TextStyle(color: stale || (battery != null && battery < 20) ? C.warn : C.muted, fontSize: 12.5)),
            if (stale)
              const Text('Posizione non aggiornata: telefono spento, senza rete o GPS fermo',
                  style: TextStyle(color: C.warn, fontSize: 12.5)),
          ]),
        ),
        // la chat è per chi segue tutti gli impianti (come le posizioni)
        if (positions)
        ListenableBuilder(
          listenable: centrale,
          builder: (context, _) {
            final n = centrale.chatUnread[g['id']] ?? 0;
            return IconButton(
              tooltip: 'Chat con ${g['name'] ?? g['username']}',
              icon: Badge(
                isLabelVisible: n > 0,
                label: Text('$n'),
                backgroundColor: C.alarm,
                child: Icon(Icons.chat_bubble_outline, color: C.accent, semanticLabel: 'Chat con ${g['name'] ?? g['username']}'),
              ),
              onPressed: () => openGuardChat(context, centrale, g),
            );
          },
        ),
        if (positions && lat != null && lon != null)
          IconButton(
              tooltip: 'Apri sulla mappa',
              icon: const Icon(Icons.map_outlined, color: C.accent),
              onPressed: () => openLink(context, mapUri(lat: lat, lon: lon))),
      ]),
    );
  }
}

class _Rounds extends StatefulWidget {
  const _Rounds({required this.centrale});
  final Centrale centrale;
  @override
  State<_Rounds> createState() => _RoundsState();
}

class _RoundsState extends State<_Rounds> with LiveLoad {
  @override
  Centrale get centrale => widget.centrale;
  @override
  Set<String> get topics => const {'round_run', 'guards', 'reload'};

  List<Map<String, dynamic>> rounds = [];
  List<Map<String, dynamic>> runs = [];

  @override
  void initState() {
    super.initState();
    startLive();
  }

  @override
  void dispose() {
    stopLive();
    super.dispose();
  }

  @override
  Future<void> load() async {
    final r = await Future.wait([
      centrale.api!.send('GET', '/api/rounds'),
      centrale.api!.send('GET', '/api/runs', query: {'limit': '40'}),
    ]);
    rounds = rows((r[0] as Map)['rounds']);
    runs = rows((r[1] as Map)['runs']);
    int rank(Map<String, dynamic> x) => x['enabled'] == 0 ? 2 : (x['late_minutes'] != null ? 0 : 1);
    rounds.sort((a, b) {
      final k = rank(a).compareTo(rank(b));
      return k != 0 ? k : '${a['name']}'.toLowerCase().compareTo('${b['name']}'.toLowerCase());
    });
  }

  @override
  Widget build(BuildContext context) {
    if (loadError != null && !loaded) return ErrorBox(loadError!, onRetry: reload);
    if (!loaded) return const Center(child: CircularProgressIndicator());
    if (rounds.isEmpty) {
      return const Empty(
        icon: Icons.route_outlined,
        title: 'Nessun giro ronda',
        text: 'I giri, con i punti da controllare e i QR da stampare, si creano dalla pagina web in Guardie › Giri ronda.',
      );
    }
    final open = runs.where((x) => x['ended_at'] == null).toList();
    final done = runs.where((x) => x['ended_at'] != null).toList();
    return RefreshIndicator(
      onRefresh: reload,
      child: ListView(children: [
        if (loadError != null) ErrorBox(loadError!, onRetry: reload),
        if (open.isNotEmpty) ...[
          const Section('In corso adesso'),
          for (final x in open) _RunTile(run: x),
        ],
        const Section('Giri da fare'),
        for (final r in rounds) _RoundTile(r: r),
        if (done.isNotEmpty) ...[
          const Section('Ultimi giri fatti'),
          for (final x in done) _RunTile(run: x),
        ],
      ]),
    );
  }
}

class _RoundTile extends StatelessWidget {
  const _RoundTile({required this.r});
  final Map<String, dynamic> r;

  @override
  Widget build(BuildContext context) {
    final late = (r['late_minutes'] as num?)?.toInt();
    final last = r['last_run'] as Map?;
    final off = r['enabled'] == 0;
    final (state, col) = off
        ? ('Sospeso', C.muted)
        : late != null
            ? ('In ritardo di $late min', C.alarm)
            : r['due_at'] != null
                ? ('Da fare entro le ${hm(when(r['due_at']))}', C.ok)
                : ('A richiesta', C.muted);
    return ListTile(
      title: Text('${r['name']}'),
      subtitle: Text([
        if ('${r['account'] ?? ''}'.isNotEmpty) 'impianto ${r['account']}',
        if (last != null)
          'ultimo: ${last['guard_name'] ?? ''} ${hm(when(last['started_at']))} (${last['done'] ?? 0}/${last['points'] ?? 0} punti)'
        else
          'mai fatto',
      ].join(' · ')),
      trailing: Pill(state, col),
    );
  }
}

class _RunTile extends StatelessWidget {
  const _RunTile({required this.run});
  final Map<String, dynamic> run;

  @override
  Widget build(BuildContext context) {
    final points = (run['points'] as num?)?.toInt() ?? 0;
    final done = (run['done'] as num?)?.toInt() ?? 0;
    final ended = run['ended_at'] != null;
    final full = points > 0 && done >= points;
    final col = !ended ? C.accent : (full ? C.ok : C.warn);
    final note = '${run['note'] ?? ''}'.trim();
    return ListTile(
      leading: Icon(!ended ? Icons.directions_walk : (full ? Icons.check_circle_outline : Icons.report_outlined), color: col),
      title: Text('${run['round_name'] ?? ''} · ${run['guard_name'] ?? ''}'),
      subtitle: Text([
        'iniziato ${hm(when(run['started_at']))}',
        if (ended) 'finito ${hm(when(run['ended_at']))}',
        if (note.isNotEmpty) 'nota: $note',
      ].join(' · ')),
      trailing: Pill(ended && !full ? 'Incompleto $done/$points' : '$done/$points punti', col),
    );
  }
}
