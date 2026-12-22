import 'dart:async';

import 'package:flutter/material.dart';

import '../background.dart';
import '../centrale.dart';
import '../desktop.dart';
import '../live.dart';
import '../models.dart';
import '../theme.dart';
import 'event.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.centrale});
  final Centrale centrale;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> with WidgetsBindingObserver {
  int _tab = 0;
  StreamSubscription<AlarmEvent>? _sub;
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
    _sub?.cancel();
    super.dispose();
  }

  void open(AlarmEvent e) {
    setState(() => _banner = null);
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => EventScreen(centrale: c, event: e)));
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final pages = [
      _AlarmList(centrale: c, onOpen: open),
      _PlantList(centrale: c),
      _EventList(centrale: c, onOpen: open),
    ];
    final count = c.pending.length;
    final destinations = [
      (Icons.notifications_active_outlined, 'Allarmi', count),
      (Icons.home_work_outlined, 'Impianti', 0),
      (Icons.list_alt, 'Eventi', 0),
    ];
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
      Expanded(child: pages[_tab]),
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
              if (v == 'esci') await c.logout();
            },
            itemBuilder: (_) => [
              PopupMenuItem(enabled: false, child: Text('${c.me?.fullName ?? ''} · ${c.saved?.server.host ?? ''}')),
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
      return const _Empty(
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

class _EventList extends StatelessWidget {
  const _EventList({required this.centrale, required this.onOpen});
  final Centrale centrale;
  final void Function(AlarmEvent) onOpen;

  @override
  Widget build(BuildContext context) {
    final list = centrale.events;
    if (list.isEmpty) {
      return const _Empty(icon: Icons.inbox_outlined, title: 'Nessun evento', text: 'Gli ultimi eventi ricevuti compaiono qui.');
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
      return const _Empty(icon: Icons.home_work_outlined, title: 'Nessun impianto', text: 'Gli impianti che vedi compaiono qui.');
    }
    return RefreshIndicator(
      onRefresh: () => centrale.refresh(quiet: true),
      child: ListView.separated(
        itemCount: list.length,
        separatorBuilder: (_, __) => const Divider(height: 1),
        itemBuilder: (_, i) {
          final p = list[i];
          final armCol = switch (p.arm) { 'armed' => C.alarm, 'partial' => C.warn, 'disarmed' => C.ok, _ => C.muted };
          return Padding(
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
          );
        },
      ),
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty({required this.icon, required this.title, required this.text});
  final IconData icon;
  final String title;
  final String text;

  @override
  Widget build(BuildContext context) => ListView(children: [
        const SizedBox(height: 80),
        Icon(icon, size: 48, color: C.muted),
        const SizedBox(height: 12),
        Text(title, textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 4),
        Text(text, textAlign: TextAlign.center, style: const TextStyle(color: C.muted)),
      ]);
}
