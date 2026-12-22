import 'dart:async';

import 'package:flutter/material.dart';

import '../background.dart';
import '../centrale.dart';
import '../desktop.dart';
import '../live.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart';
import 'event.dart';
import 'guard_chat.dart';
import 'guards.dart';
import 'plant.dart';
import 'system.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.centrale});
  final Centrale centrale;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> with WidgetsBindingObserver {
  int _tab = 0;
  StreamSubscription<AlarmEvent>? _sub;
  StreamSubscription<Map<String, dynamic>>? _chatSub;
  AlarmEvent? _banner;
  bool _batteryOk = true;

  Centrale get c => widget.centrale;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _sub = c.incoming.listen((e) {
      setState(() {
        _banner = e;
        _tab = 0;
      });
      Desktop.instance.bringToFront();
    });
    // messaggio di una guardia: avviso in basso con «Apri» (la scheda Guardie mostra quanti)
    _chatSub = c.chat.listen((m) {
      final msg = m['message'];
      if (msg is! Map || msg['from_guard'] != true || !mounted || c.openChatGuard == m['guard_id']) return;
      final text = '${msg['text'] ?? ''}'.trim();
      final who = '${msg['author'] ?? 'Guardia'}';
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        duration: const Duration(seconds: 8),
        content: Text('$who: ${text.isEmpty ? 'ha mandato una foto' : text}', maxLines: 2, overflow: TextOverflow.ellipsis),
        action: SnackBarAction(
          label: 'Apri',
          onPressed: () => openGuardChat(context, c, {'id': m['guard_id'], 'name': who}),
        ),
      ));
      Desktop.instance.bringToFront();
    });
    _checkBattery();
  }

  Future<void> _checkBattery() async {
    final ok = await AndroidService.batteryOk;
    if (mounted) setState(() => _batteryOk = ok);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      c.retry();
      _checkBattery();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _chatSub?.cancel();
    _sub?.cancel();
    super.dispose();
  }

  void open(AlarmEvent e) {
    setState(() => _banner = null);
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => EventScreen(centrale: c, event: e)));
  }

  /// Per passare a un'altra centrale si esce da questa: l'indirizzo si scrive nella schermata di accesso.
  Future<bool> _changeServer(BuildContext context) async =>
      await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Cambiare centrale?'),
          content: Text('Esci da ${c.saved?.server.host ?? 'questa centrale'} e smetti di ricevere i suoi allarmi. '
              'Nella schermata di accesso scrivi l\'indirizzo della nuova centrale, il nome utente e la password.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annulla')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Cambia')),
          ],
        ),
      ) ==
      true;

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final count = c.pending.length;
    // schede secondo i permessi del gruppo: chi non ha una funzione non ne vede la scheda
    final tabs = <(IconData, String, int, Widget Function())>[
      (Icons.notifications_active_outlined, 'Allarmi', count, () => _AlarmList(centrale: c, onOpen: open)),
      if (c.can('guards.manage')) (Icons.badge_outlined, 'Guardie', c.chatUnreadTotal, () => GuardsPage(centrale: c)),
      (Icons.home_work_outlined, 'Impianti', 0, () => _PlantList(centrale: c)),
      (Icons.list_alt, 'Eventi', 0, () => _EventList(centrale: c, onOpen: open)),
      if (systemPerms.any(c.can)) (Icons.monitor_heart_outlined, 'Sistema', 0, () => SystemPage(centrale: c)),
    ];
    if (_tab >= tabs.length) _tab = 0;
    final destinations = [for (final t in tabs) (t.$1, t.$2, t.$3)];
    Widget badge(IconData i, int n) =>
        n > 0 ? Badge(label: Text('$n'), backgroundColor: C.alarm, child: Icon(i)) : Icon(i);

    final body = Column(children: [
      _LinkBar(centrale: c),
      if (!_batteryOk)
        _Notice(
          text: 'Il risparmio energetico può fermare gli allarmi con lo schermo spento.',
          action: 'Correggi',
          onTap: () async {
            await AndroidService.askPermissions();
            _checkBattery();
          },
        ),
      if (_banner != null && _banner!.pending)
        _AlarmBanner(event: _banner!, onOpen: () => open(_banner!), onDismiss: () => setState(() => _banner = null)),
      Expanded(child: KeyedSubtree(key: ValueKey(tabs[_tab].$2), child: tabs[_tab].$4())),
    ]);

    return Scaffold(
      appBar: AppBar(
        title: const Text.rich(TextSpan(children: [
          TextSpan(text: 'Vegl-'),
          TextSpan(text: 'IO', style: TextStyle(color: C.accent, fontWeight: FontWeight.w700)),
        ])),
        actions: [
          IconButton(
              tooltip: 'Aggiorna', icon: const Icon(Icons.refresh), onPressed: () => c.refresh(quiet: true)),
          PopupMenuButton<String>(
            tooltip: 'Account',
            icon: const Icon(Icons.account_circle_outlined),
            onSelected: (v) async {
              if (v == 'web' && c.saved != null && context.mounted) await openLink(context, c.saved!.server);
              if (v == 'esci') await c.logout();
              if (v == 'centrale' && context.mounted && await _changeServer(context)) await c.logout();
            },
            itemBuilder: (_) => [
              PopupMenuItem(enabled: false, child: Text('${c.me?.fullName ?? ''} · ${c.saved?.server.host ?? ''}')),
              if (c.saved != null) const PopupMenuItem(value: 'web', child: Text('Apri la pagina web della centrale')),
              const PopupMenuItem(value: 'centrale', child: Text('Cambia centrale')),
              const PopupMenuItem(value: 'esci', child: Text('Esci (non ricevi più gli allarmi)')),
            ],
          ),
        ],
      ),
      body: wide
          ? Row(children: [
              NavigationRail(
                selectedIndex: _tab,
                onDestinationSelected: (i) => setState(() => _tab = i),
                labelType: NavigationRailLabelType.all,
                destinations: [
                  for (final d in destinations)
                    NavigationRailDestination(icon: badge(d.$1, d.$3), label: Text(d.$2)),
                ],
              ),
              const VerticalDivider(width: 1),
              Expanded(child: body),
            ])
          : body,
      bottomNavigationBar: wide
          ? null
          : NavigationBar(
              selectedIndex: _tab,
              onDestinationSelected: (i) => setState(() => _tab = i),
              destinations: [
                for (final d in destinations) NavigationDestination(icon: badge(d.$1, d.$3), label: d.$2),
              ],
            ),
    );
  }
}

class _LinkBar extends StatelessWidget {
  const _LinkBar({required this.centrale});
  final Centrale centrale;

  @override
  Widget build(BuildContext context) {
    final (color, text) = switch (centrale.link) {
      LinkState.online => (C.ok, 'In ascolto'),
      LinkState.connecting => (C.warn, 'Collegamento…'),
      LinkState.offline => (C.alarm, 'Non collegato: ${centrale.linkDetail}. Riprovo da solo.'),
      LinkState.ended => (C.alarm, 'Sessione terminata'),
    };
    return Container(
      width: double.infinity,
      color: centrale.link == LinkState.offline ? const Color(0xFF2A1216) : C.panel,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 7),
      child: Row(children: [
        Container(width: 9, height: 9, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
        const SizedBox(width: 10),
        Expanded(child: Text(text, style: TextStyle(color: color == C.ok ? C.text : color, fontSize: 13))),
        if (centrale.link == LinkState.offline)
          TextButton(onPressed: centrale.retry, child: const Text('Riprova ora')),
      ]),
    );
  }
}

class _Notice extends StatelessWidget {
  const _Notice({required this.text, required this.action, required this.onTap});
  final String text;
  final String action;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Container(
        color: const Color(0xFF2B2212),
        padding: const EdgeInsets.fromLTRB(16, 4, 8, 4),
        child: Row(children: [
          const Icon(Icons.battery_alert, color: C.warn, size: 18),
          const SizedBox(width: 10),
          Expanded(child: Text(text, style: const TextStyle(color: C.warn, fontSize: 13))),
          TextButton(onPressed: onTap, child: Text(action)),
        ]),
      );
}

class _AlarmBanner extends StatelessWidget {
  const _AlarmBanner({required this.event, required this.onOpen, required this.onDismiss});
  final AlarmEvent event;
  final VoidCallback onOpen;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    final col = C.forCategory(event.category);
    return Material(
      color: col,
      child: InkWell(
        onTap: onOpen,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 4, 12),
          child: Row(children: [
            const Icon(Icons.warning_amber_rounded, color: Colors.white, size: 28),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${event.categoryText} · ${event.site}',
                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 16)),
                Text([event.description, event.whereText].where((s) => s.isNotEmpty).join(' · '),
                    style: const TextStyle(color: Colors.white)),
              ]),
            ),
            TextButton(
                onPressed: onOpen,
                style: TextButton.styleFrom(foregroundColor: Colors.white),
                child: const Text('Gestisci')),
            IconButton(
                tooltip: 'Nascondi', onPressed: onDismiss, icon: const Icon(Icons.close, color: Colors.white)),
          ]),
        ),
      ),
    );
  }
}

/// Riga di un evento: striscia colorata per categoria, sito, descrizione, zona e ora.
class EventTile extends StatelessWidget {
  const EventTile({super.key, required this.event, required this.onTap, this.showState = false});
  final AlarmEvent event;
  final VoidCallback onTap;
  final bool showState;

  @override
  Widget build(BuildContext context) {
    final e = event;
    final col = C.forCategory(e.category);
    final state = e.pending
        ? (e.takenBy.isEmpty ? 'Da prendere in carico' : 'In carico a ${e.takenBy}')
        : (e.acked ? 'Chiuso${e.ackedBy.isNotEmpty ? ' da ${e.ackedBy}' : ''}' : '');
    return InkWell(
      onTap: onTap,
      child: Container(
        decoration: BoxDecoration(
          color: e.pending ? col.withValues(alpha: .08) : null,
          border: Border(left: BorderSide(color: col, width: 4), bottom: const BorderSide(color: C.line)),
        ),
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(e.site, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 2),
              Text.rich(TextSpan(children: [
                TextSpan(text: e.categoryText, style: TextStyle(color: col, fontWeight: FontWeight.w600)),
                TextSpan(text: '  ${e.description}'),
              ])),
              if (e.whereText.isNotEmpty) Text(e.whereText, style: Theme.of(context).textTheme.bodySmall),
              if (showState && state.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 3),
                  child: Text(state,
                      style: TextStyle(
                          fontSize: 12.5, color: e.pending && e.takenBy.isEmpty ? col : C.muted)),
                ),
            ]),
          ),
          const SizedBox(width: 10),
          Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text(hm(e.receivedAt), style: const TextStyle(color: C.ink, fontFeatures: [FontFeature.tabularFigures()])),
            Text(e.account, style: Theme.of(context).textTheme.bodySmall),
            if (e.inTest) const Text('in test', style: TextStyle(color: C.warn, fontSize: 12)),
          ]),
        ]),
      ),
    );
  }
}

class _AlarmList extends StatelessWidget {
  const _AlarmList({required this.centrale, required this.onOpen});
  final Centrale centrale;
  final void Function(AlarmEvent) onOpen;

  @override
  Widget build(BuildContext context) {
    final list = centrale.pending;
    if (list.isEmpty) {
      return const Empty(
        icon: Icons.verified_user_outlined,
        title: 'Nessun allarme da gestire',
        text: 'Quando arriva un allarme lo vedi qui e il dispositivo suona.',
      );
    }
    return RefreshIndicator(
      onRefresh: () => centrale.refresh(quiet: true),
      child: ListView.builder(
        itemCount: list.length,
        itemBuilder: (_, i) => EventTile(event: list[i], onTap: () => onOpen(list[i]), showState: true),
      ),
    );
  }
}

/// Registro eventi: ricerca, solo allarmi, e pagine più vecchie chieste alla centrale.
class _EventList extends StatefulWidget {
  const _EventList({required this.centrale, required this.onOpen});
  final Centrale centrale;
  final void Function(AlarmEvent) onOpen;
  @override
  State<_EventList> createState() => _EventListState();
}

class _EventListState extends State<_EventList> {
  final _search = TextEditingController();
  final List<AlarmEvent> _older = [];
  bool _alarmsOnly = false;
  bool _loading = false;
  bool _end = false;
  String? _error;

  Centrale get c => widget.centrale;

  List<AlarmEvent> get _all {
    final seen = <int>{};
    return [...c.events, ..._older].where((e) => seen.add(e.id)).toList()..sort((a, b) => b.id.compareTo(a.id));
  }

  bool _match(AlarmEvent e, String q) {
    if (_alarmsOnly && !attention.contains(e.category)) return false;
    if (q.isEmpty) return true;
    return [e.site, e.account, e.description, e.categoryText, e.whereText, e.user, e.takenBy, e.ackedBy]
        .any((s) => s.toLowerCase().contains(q));
  }

  Future<void> _more() async {
    final all = _all;
    if (all.isEmpty) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final page = await c.api!.events(before: all.last.id, limit: 200);
      if (!mounted) return;
      setState(() {
        _older.addAll(page);
        _end = page.length < 200;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = errorText(e));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final q = _search.text.trim().toLowerCase();
    final list = _all.where((e) => _match(e, q)).toList();
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
        child: Row(children: [
          Expanded(
            child: TextField(
              controller: _search,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                isDense: true,
                prefixIcon: const Icon(Icons.search),
                hintText: 'Cerca impianto, codice, zona, utente…',
                suffixIcon: _search.text.isEmpty
                    ? null
                    : IconButton(
                        tooltip: 'Cancella la ricerca',
                        icon: const Icon(Icons.close),
                        onPressed: () => setState(_search.clear)),
              ),
            ),
          ),
          const SizedBox(width: 8),
          FilterChip(label: const Text('Solo allarmi'), selected: _alarmsOnly, onSelected: (v) => setState(() => _alarmsOnly = v)),
        ]),
      ),
      Expanded(
        child: RefreshIndicator(
          onRefresh: () => c.refresh(quiet: true),
          child: ListView.builder(
            itemCount: list.length + 1,
            itemBuilder: (_, i) {
              if (i < list.length) {
                return EventTile(event: list[i], onTap: () => widget.onOpen(list[i]), showState: true);
              }
              return Padding(
                padding: const EdgeInsets.all(16),
                child: Column(children: [
                  if (list.isEmpty)
                    Text(q.isEmpty && !_alarmsOnly ? 'Nessun evento ricevuto' : 'Nessun evento trovato tra quelli caricati',
                        style: const TextStyle(color: C.muted)),
                  if (_error != null) Text(_error!, style: const TextStyle(color: C.alarm)),
                  const SizedBox(height: 8),
                  if (!_end)
                    OutlinedButton.icon(
                      onPressed: _loading ? null : _more,
                      icon: _loading
                          ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                          : const Icon(Icons.history),
                      label: const Text('Carica eventi più vecchi'),
                    )
                  else
                    const Text('Non ci sono eventi più vecchi', style: TextStyle(color: C.muted)),
                ]),
              );
            },
          ),
        ),
      ),
    ]);
  }
}

class _PlantList extends StatelessWidget {
  const _PlantList({required this.centrale});
  final Centrale centrale;

  @override
  Widget build(BuildContext context) {
    final list = [...centrale.plants]..sort((a, b) {
        int rank(Plant p) => p.state == 'offline' ? 0 : (p.unacked > 0 ? 1 : 2);
        final r = rank(a).compareTo(rank(b));
        return r != 0 ? r : a.name.toLowerCase().compareTo(b.name.toLowerCase());
      });
    if (list.isEmpty) {
      return const Empty(icon: Icons.home_work_outlined, title: 'Nessun impianto', text: 'Gli impianti che vedi compaiono qui.');
    }
    return RefreshIndicator(
      onRefresh: () => centrale.refresh(quiet: true),
      child: ListView.separated(
        itemCount: list.length,
        separatorBuilder: (_, __) => const Divider(height: 1),
        itemBuilder: (_, i) {
          final p = list[i];
          final armCol = switch (p.arm) { 'armed' => C.alarm, 'partial' => C.warn, 'disarmed' => C.ok, _ => C.muted };
          return InkWell(
            onTap: () => Navigator.of(context)
                .push(MaterialPageRoute(builder: (_) => PlantScreen(centrale: centrale, account: p.account))),
            child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(child: Text(p.name, style: Theme.of(context).textTheme.titleMedium)),
                if (p.unacked > 0)
                  Badge(label: Text('${p.unacked}'), backgroundColor: C.alarm),
              ]),
              const SizedBox(height: 3),
              Text(p.armText, style: TextStyle(color: armCol, fontWeight: FontWeight.w600, fontSize: 15)),
              const SizedBox(height: 2),
              Text(
                '${p.stateText} · ultimo contatto ${ago(p.lastSeen)} · ${p.account}${p.inTest ? ' · in test' : ''}',
                style: TextStyle(color: p.state == 'offline' ? C.alarm : C.muted, fontSize: 12.5),
              ),
              if (p.partitions.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Wrap(spacing: 6, runSpacing: 6, children: [
                    for (final part in p.partitions)
                      Chip(
                        visualDensity: VisualDensity.compact,
                        label: Text(
                            '${part['area']} ${part['name'] ?? ''} · ${armLabel[part['state']] ?? part['state'] ?? ''}',
                            style: const TextStyle(fontSize: 12)),
                      ),
                  ]),
                ),
            ]),
            ),
          );
        },
      ),
    );
  }
}

