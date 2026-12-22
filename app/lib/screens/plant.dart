// Scheda di un impianto: stato, aree, cliente, rubrica, procedura, telecamere e ultimi eventi.
import 'package:flutter/material.dart';

import '../centrale.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart';
import 'event.dart';
import 'home.dart' show EventTile;
import 'loader.dart';

class PlantScreen extends StatefulWidget {
  const PlantScreen({super.key, required this.centrale, required this.account});
  final Centrale centrale;
  final String account;
  @override
  State<PlantScreen> createState() => _PlantScreenState();
}

class _PlantScreenState extends State<PlantScreen> with LiveLoad {
  @override
  Centrale get centrale => widget.centrale;
  @override
  Set<String> get topics => const {'accounts', 'notices', 'reload'};

  Map<String, dynamic>? customer;
  List<AlarmEvent> events = [];

  @override
  void initState() {
    super.initState();
    centrale.addListener(_tick);
    startLive();
  }

  @override
  void dispose() {
    centrale.removeListener(_tick);
    stopLive();
    super.dispose();
  }

  void _tick() {
    if (mounted) setState(() {});
  }

  @override
  Future<void> load() async {
    final a = centrale.api!;
    final list = await a.send('GET', '/api/events', query: {'account': widget.account, 'limit': '40'});
    events = ((list as List?) ?? const []).whereType<Map>().map((m) => AlarmEvent(m.cast<String, dynamic>())).toList();
    if (centrale.can('customers.view')) {
      final all = rows((await a.send('GET', '/api/customers') as Map)['customers']);
      final hit = all.where((x) => '${x['account']}' == widget.account).firstOrNull;
      customer = hit == null ? null : (await a.send('GET', '/api/customers/${hit['id']}') as Map).cast<String, dynamic>();
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = centrale.plants.where((x) => x.account == widget.account).firstOrNull;
    final cu = customer;
    String f(String k) => cu == null ? '' : '${cu[k] ?? ''}'.trim();
    final title = f('name').isNotEmpty ? f('name') : (p?.name ?? 'Impianto ${widget.account}');
    final address = [f('address'), f('city')].where((s) => s.isNotEmpty).join(', ');
    final cams = rows(cu?['camera_list']);
    final contacts = contactLines(cu);
    final armCol = switch (p?.arm) { 'armed' => C.alarm, 'partial' => C.warn, 'disarmed' => C.ok, _ => C.muted };

    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.only(bottom: 24), children: [
          if (loadError != null) ErrorBox(loadError!, onRetry: reload),
          if (p != null)
            Container(
              color: C.panel,
              padding: const EdgeInsets.fromLTRB(18, 14, 18, 14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(p.armText, style: TextStyle(color: armCol, fontWeight: FontWeight.w700, fontSize: 20)),
                const SizedBox(height: 4),
                Text('${p.stateText} · ultimo contatto ${ago(p.lastSeen)} · codice ${p.account}${p.inTest ? ' · in test' : ''}',
                    style: TextStyle(color: p.state == 'offline' ? C.alarm : C.muted)),
                if (f('today').isNotEmpty) Text('Oggi: ${f('today')}', style: const TextStyle(color: C.muted)),
                if (p.partitions.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Wrap(spacing: 6, runSpacing: 6, children: [
                      for (final part in p.partitions)
                        Pill('Area ${part['area']} ${part['name'] ?? ''}: ${armLabel[part['state']] ?? part['state'] ?? 'non noto'}',
                            switch (part['state']) { 'armed' => C.alarm, 'partial' => C.warn, 'disarmed' => C.ok, _ => C.muted }),
                    ]),
                  ),
              ]),
            ),
          if (!loaded && loadError == null)
            const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          if (cu != null) ...[
            const Section('Cliente e contatti'),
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
            if (contacts.isEmpty) Line(Icons.contacts_outlined, f('contacts'), selectable: true),
            Line(Icons.mail_outline, f('email'), selectable: true),
            if (f('keyword').isNotEmpty) Line(Icons.key_outlined, 'Parola d\'ordine: ${f('keyword')}', selectable: true),
            if (f('procedure').isNotEmpty) ...[
              const Section('Cosa fare (procedura)'),
              Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 18),
                  child: SelectableText(f('procedure'), style: const TextStyle(color: C.ink, height: 1.45))),
            ],
            if (cams.isNotEmpty) ...[
              const Section('Telecamere'),
              for (final cam in cams)
                ListTile(
                  dense: true,
                  leading: const Icon(Icons.videocam_outlined, color: C.muted),
                  title: Text('${cam['name'] ?? cam['url']}'),
                  trailing: const Icon(Icons.open_in_new, size: 18),
                  onTap: () {
                    final u = Uri.tryParse('${cam['url']}');
                    if (u != null) openLink(context, u);
                  },
                ),
            ],
            if (f('notes').isNotEmpty) ...[
              const Section('Note sul cliente'),
              Padding(padding: const EdgeInsets.symmetric(horizontal: 18), child: SelectableText(f('notes'))),
            ],
          ],
          if (loaded && cu == null && centrale.can('customers.view'))
            const Padding(
              padding: EdgeInsets.all(18),
              child: Text('Nessuna scheda cliente per questo impianto: si crea dalla pagina web in Impianti.',
                  style: TextStyle(color: C.muted)),
            ),
          const Section('Ultimi eventi'),
          if (loaded && events.isEmpty)
            const Padding(padding: EdgeInsets.fromLTRB(18, 0, 18, 8), child: Text('Nessun evento', style: TextStyle(color: C.muted))),
          for (final e in events)
            EventTile(
              event: e,
              showState: true,
              onTap: () => Navigator.of(context)
                  .push(MaterialPageRoute(builder: (_) => EventScreen(centrale: centrale, event: e))),
            ),
        ]),
      ),
    );
  }
}
