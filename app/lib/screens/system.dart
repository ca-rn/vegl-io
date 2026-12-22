// Stato del sistema per chi gestisce la centrale: nodo e riserva, ricevitori, copie di sicurezza,
// incidenti, chi è collegato. Solo lettura (più «fai una copia adesso»): la configurazione resta sulla pagina web.
import 'package:flutter/material.dart';

import '../centrale.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart';
import 'loader.dart';

/// Si vede la scheda se il gruppo ha almeno uno di questi permessi.
const systemPerms = {'receivers', 'backups', 'security', 'settings', 'users', 'audit'};

class SystemPage extends StatefulWidget {
  const SystemPage({super.key, required this.centrale});
  final Centrale centrale;
  @override
  State<SystemPage> createState() => _SystemPageState();
}

class _SystemPageState extends State<SystemPage> with LiveLoad {
  @override
  Centrale get centrale => widget.centrale;
  @override
  Set<String> get topics => const {'node', 'incident', 'presence', 'reload'};

  Map<String, dynamic>? dash;
  Map<String, dynamic>? receivers;
  Map<String, dynamic>? backups;
  List<Map<String, dynamic>> incidents = [];
  final Map<String, Object> errors = {};
  bool busy = false;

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

  /// Ogni parte si legge per conto suo: se una non va (permesso, centrale vecchia) le altre si vedono lo stesso.
  Future<Map<String, dynamic>?> _part(String key, String path) async {
    try {
      final r = await centrale.api!.send('GET', path);
      errors.remove(key);
      return (r as Map).cast<String, dynamic>();
    } catch (e) {
      errors[key] = e;
      return null;
    }
  }

  @override
  Future<void> load() async {
    final c = centrale;
    final r = await Future.wait([
      c.can('events.view') ? _part('dash', '/api/dashboard') : Future.value(null),
      c.can('receivers') ? _part('rx', '/api/receivers') : Future.value(null),
      c.can('backups') ? _part('bk', '/api/backups') : Future.value(null),
      c.can('security') ? _part('inc', '/api/security/incidents') : Future.value(null),
    ]);
    dash = r[0];
    receivers = r[1];
    backups = r[2];
    incidents = rows(r[3]?['incidents']).where((i) => i['status'] != 'chiuso').toList();
  }

  Future<void> _backupNow() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Fare una copia di sicurezza adesso?'),
        content: const Text('La centrale salva una copia completa del database nella cartella delle copie. '
            'Le copie più vecchie oltre il numero da tenere vengono tolte da sole.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annulla')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Fai la copia')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => busy = true);
    try {
      final r = await centrale.api!.send('POST', '/api/backups') as Map;
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Copia fatta: ${r['name']}')));
      await reload();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!loaded && loadError == null) return const Center(child: CircularProgressIndicator());
    final node = (dash?['node'] ?? receivers?['node']) as Map?;
    return RefreshIndicator(
      onRefresh: reload,
      child: ListView(padding: const EdgeInsets.only(bottom: 24), children: [
        if (loadError != null) ErrorBox(loadError!, onRetry: reload),
        if (node != null) ..._node(node),
        if (dash != null) ..._today(dash!),
        if (receivers != null) ..._receivers(receivers!),
        if (backups != null) ..._backups(backups!),
        if (centrale.can('security')) ..._incidents(),
        for (final e in errors.values) ErrorBox(e, onRetry: reload),
        const Section('Configurazione'),
        Padding(
          padding: const EdgeInsets.fromLTRB(18, 0, 18, 8),
          child: Text(
            'Utenti, gruppi, ricevitori, impostazioni, monitor del sinottico e registro delle attività '
            'si gestiscono dalla pagina web della centrale, in Gestione.',
            style: const TextStyle(color: C.muted),
          ),
        ),
        if (centrale.saved != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 18),
            child: Align(
              alignment: Alignment.centerLeft,
              child: OutlinedButton.icon(
                onPressed: () => openLink(context, centrale.saved!.server),
                icon: const Icon(Icons.open_in_browser),
                label: const Text('Apri la pagina web'),
              ),
            ),
          ),
      ]),
    );
  }

  List<Widget> _node(Map node) {
    final replica = node['role'] == 'replica';
    final reps = rows(node['replicas']);
    final (state, col) = replica
        ? (node['writable'] == true
            ? ('Riserva ATTIVA: ha preso il posto della principale', C.warn)
            : ('Riserva in attesa: copia i dati della principale', C.ok))
        : ('Centrale principale attiva', C.ok);
    return [
      const Section('Questa centrale'),
      Line(Icons.dns_outlined, state, color: col),
      Line(Icons.info_outline, 'Versione ${node['version'] ?? ''}'),
      if (replica) ...[
        Line(Icons.sync, 'Ultimo contatto con la principale: ${ago(when(node['last_contact']))}'),
        Line(Icons.copy_all_outlined, 'Ultima copia completa: ${ago(when(node['last_copy']))}'),
        if ('${node['error'] ?? ''}'.isNotEmpty) Line(Icons.error_outline, '${node['error']}', color: C.alarm),
      ],
      if (!replica && reps.isEmpty)
        const Line(Icons.warning_amber_outlined, 'Nessun nodo di riserva: se questo server si ferma, la centrale si ferma.',
            color: C.warn),
      for (final r in reps)
        Line(Icons.dns_outlined,
            'Riserva «${r['name']}»: ${r['enabled'] == 0 ? 'disattivata' : 'ultimo contatto ${ago(when(r['last_seen']))}'}',
            color: r['enabled'] == 0 ? C.muted : _ageColor(when(r['last_seen']), 120)),
    ];
  }

  List<Widget> _today(Map<String, dynamic> d) {
    final t = (d['today'] as Map?) ?? const {};
    final ops = rows(d['operators']);
    final disp = rows(d['dispatches']);
    final avg = (t['avg_take_seconds'] as num?)?.toInt();
    return [
      const Section('Oggi in sala'),
      Line(Icons.notifications_active_outlined,
          '${t['alarms'] ?? 0} allarmi su ${t['events'] ?? 0} eventi · ${t['closed'] ?? 0} chiusi, di cui ${t['false'] ?? 0} falsi'),
      if (avg != null) Line(Icons.timer_outlined, 'Presa in carico media: ${avg < 60 ? '$avg secondi' : '${(avg / 60).round()} minuti'}'),
      Line(Icons.local_police_outlined, disp.isEmpty ? 'Nessun intervento sul posto aperto' : '${disp.length} interventi sul posto aperti'),
      Line(Icons.people_outline,
          ops.isEmpty ? 'Nessun operatore collegato' : 'Collegati: ${ops.map((o) => (o['full_name'] ?? '').toString().isNotEmpty ? o['full_name'] : o['username']).join(', ')}',
          color: ops.isEmpty ? C.warn : null),
    ];
  }

  List<Widget> _receivers(Map<String, dynamic> d) {
    final list = rows(d['receivers']);
    return [
      Section('Ricevitori (${d['mode'] == 'integrato' ? 'dentro la centrale' : 'separati'})'),
      if (list.isEmpty) const Line(Icons.warning_amber_outlined, 'Nessun ricevitore configurato', color: C.alarm),
      for (final r in list)
        Builder(builder: (_) {
          final (state, col) = switch (r['state']) {
            'online' => ('In funzione', C.ok),
            'offline' => ('Non risponde', C.alarm),
            'disabled' => ('Disattivato', C.muted),
            _ => ('Mai collegato', C.warn),
          };
          final kind = r['kind'] == 'replica' ? 'Nodo di riserva' : (r['role'] == 'primary' ? 'Ricevitore principale' : 'Ricevitore di riserva');
          final ports = r['kind'] == 'replica' ? '' : 'porte TCP ${_ports(r['tcp_ports'])} · UDP ${_ports(r['udp_ports'])}';
          return ListTile(
            dense: true,
            contentPadding: const EdgeInsets.fromLTRB(18, 0, 12, 0),
            leading: Icon(r['kind'] == 'replica' ? Icons.dns_outlined : Icons.settings_input_antenna, color: col),
            title: Text('${r['name']} · $kind'),
            subtitle: Text([if (ports.isNotEmpty) ports, if (r['last_seen'] != null) 'ultimo contatto ${ago(when(r['last_seen']))}'].join(' · ')),
            trailing: Pill(state, col),
          );
        }),
    ];
  }

  static String _ports(Object? v) => '$v'.replaceAll(RegExp(r'[\[\]\s"]'), '').replaceAll(',', ', ');

  List<Widget> _backups(Map<String, dynamic> d) {
    final list = rows(d['backups'])..sort((a, b) => '${b['at']}'.compareTo('${a['at']}'));
    final last = list.isEmpty ? null : when(list.first['at']);
    final db = (d['db'] as Map?) ?? const {};
    final mb = ((db['size'] as num?) ?? 0) / 1048576;
    return [
      Section('Copie di sicurezza',
          trailing: TextButton.icon(
              onPressed: busy ? null : _backupNow, icon: const Icon(Icons.save_outlined), label: const Text('Fai una copia adesso'))),
      Line(Icons.history,
          last == null ? 'Nessuna copia presente' : 'Ultima copia ${ago(last)} · ${list.length} copie tenute (al massimo ${d['keep']})',
          color: _ageColor(last, 36 * 3600)),
      Line(Icons.storage_outlined, 'Database: ${mb.toStringAsFixed(1)} MB, ${db['events'] ?? 0} eventi'),
    ];
  }

  List<Widget> _incidents() => [
        const Section('Incidenti di sicurezza aperti'),
        if (incidents.isEmpty) const Line(Icons.verified_user_outlined, 'Nessun incidente aperto', color: C.ok),
        for (final i in incidents)
          ListTile(
            dense: true,
            contentPadding: const EdgeInsets.fromLTRB(18, 0, 12, 0),
            leading: Icon(Icons.report_outlined, color: i['overdue'] == true ? C.alarm : C.warn),
            title: Text('${i['title']}'),
            subtitle: Text([
              'gravità ${i['severity']}',
              'stato ${'${i['status']}'.replaceAll('_', ' ')}',
              for (final dl in rows(i['deadlines']).where((x) => x['done'] == null))
                '${dl['label']} entro ${hm(when(dl['due']))}${dl['overdue'] == true ? ' (SCADUTO)' : ''}',
            ].join(' · ')),
          ),
      ];

  /// Verde se recente, arancio se vecchio, rosso se molto vecchio o mai.
  static Color _ageColor(DateTime? t, int okSeconds) {
    if (t == null) return C.alarm;
    final s = DateTime.now().difference(t).inSeconds;
    return s <= okSeconds ? C.ok : (s <= okSeconds * 3 ? C.warn : C.alarm);
  }
}
