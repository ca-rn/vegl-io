// Chat della sala con una guardia: messaggi in tempo reale e foto mandate dal posto.
import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../centrale.dart';
import '../models.dart';
import '../theme.dart';
import 'common.dart' show when;
import 'loader.dart';

Future<void> openGuardChat(BuildContext context, Centrale c, Map<String, dynamic> g) => Navigator.push(
      context,
      MaterialPageRoute(
          builder: (_) => GuardChatScreen(centrale: c, guardId: g['id'] as int, name: '${g['name'] ?? g['username']}')),
    );

class GuardChatScreen extends StatefulWidget {
  const GuardChatScreen({super.key, required this.centrale, required this.guardId, required this.name});
  final Centrale centrale;
  final int guardId;
  final String name;

  @override
  State<GuardChatScreen> createState() => _GuardChatScreenState();
}

class _GuardChatScreenState extends State<GuardChatScreen> {
  final _text = TextEditingController();
  final _byId = <int, Map<String, dynamic>>{};
  StreamSubscription<Map<String, dynamic>>? _sub;
  Timer? _timer;
  Object? _error;
  bool _loaded = false;
  bool _sending = false;

  Centrale get c => widget.centrale;
  Api get api => c.api!;
  String get _path => '/api/guards/${widget.guardId}/chat';

  @override
  void initState() {
    super.initState();
    c.openChatGuard = widget.guardId;
    // se la rete è caduta, i messaggi arrivati nel frattempo compaiono lo stesso
    _timer = Timer.periodic(const Duration(seconds: 20), (_) => _load());
    _sub = c.chat.listen((m) {
      if (m['guard_id'] != widget.guardId) return;
      final msg = m['message'];
      if (msg is Map) {
        setState(() => _byId[msg['id'] as int] = msg.cast<String, dynamic>());
        if (msg['from_guard'] == true) unawaited(_read());
      } else if (m['read'] == 'guard') {
        unawaited(_load()); // la guardia ha letto: si aggiorna «Letto»
      }
    });
    unawaited(_load().then((_) => _read()));
  }

  @override
  void dispose() {
    if (c.openChatGuard == widget.guardId) c.openChatGuard = null;
    _timer?.cancel();
    _sub?.cancel();
    _text.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final d = await api.send('GET', _path);
      for (final m in rows((d as Map)['messages'])) {
        _byId[m['id'] as int] = m;
      }
      _error = null;
    } on SessionEnded {
      return;
    } catch (e) {
      _error = e;
    }
    if (mounted) setState(() => _loaded = true);
  }

  Future<void> _read() async {
    try {
      await api.send('POST', '$_path/read');
    } catch (_) {
      // alla prossima apertura
    }
  }

  Future<void> _send() async {
    final t = _text.text.trim();
    if (t.isEmpty || _sending) return;
    setState(() => _sending = true);
    try {
      final m = await api.send('POST', _path, body: {'text': t});
      _text.clear();
      if (m is Map) _byId[m['id'] as int] = m.cast<String, dynamic>();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Messaggio non mandato: $e')));
      }
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ids = _byId.keys.toList()..sort((a, b) => b.compareTo(a));
    return Scaffold(
      appBar: AppBar(title: Text('Chat con ${widget.name}')),
      body: SafeArea(
        child: Column(children: [
          if (_error != null)
            Padding(
              padding: const EdgeInsets.all(12),
              child: Text('Chat non letta: $_error', style: const TextStyle(color: C.warn)),
            ),
          Expanded(
            child: !_loaded
                ? const Center(child: CircularProgressIndicator())
                : ids.isEmpty
                    ? Center(
                        child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Text('Nessun messaggio con ${widget.name}. Il messaggio arriva sul telefono della '
                              'guardia con un suono.',
                              textAlign: TextAlign.center, style: const TextStyle(color: C.muted)),
                        ),
                      )
                    : ListView.builder(
                        reverse: true,
                        padding: const EdgeInsets.fromLTRB(12, 12, 12, 8),
                        itemCount: ids.length,
                        itemBuilder: (_, i) => _Bubble(api: api, m: _byId[ids[i]]!),
                      ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 6, 8, 6),
            child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Expanded(
                child: TextField(
                  controller: _text,
                  minLines: 1,
                  maxLines: 5,
                  maxLength: 2000,
                  textCapitalization: TextCapitalization.sentences,
                  decoration: InputDecoration(hintText: 'Scrivi a ${widget.name}', counterText: ''),
                  onSubmitted: (_) => _send(),
                ),
              ),
              const SizedBox(width: 6),
              IconButton.filled(tooltip: 'Manda', icon: const Icon(Icons.send), onPressed: _sending ? null : _send),
            ]),
          ),
        ]),
      ),
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.api, required this.m});
  final Api api;
  final Map<String, dynamic> m;

  @override
  Widget build(BuildContext context) {
    final fromGuard = m['from_guard'] == true;
    final photo = '${m['photo'] ?? ''}';
    final text = '${m['text'] ?? ''}';
    final site = '${m['site'] ?? ''}';
    final head = ['${m['author'] ?? ''}', hm(when(m['at'])), if (site.isNotEmpty) site].where((x) => x.isNotEmpty).join(' · ');
    final status = fromGuard ? '' : (m['read_at'] != null ? 'Letto dalla guardia' : 'Arrivato');
    Widget image({BoxFit fit = BoxFit.cover}) => Image.network(api.url(photo).toString(),
        headers: api.headers,
        fit: fit,
        errorBuilder: (context, error, stack) => const Padding(
              padding: EdgeInsets.all(12),
              child: Text('Foto non disponibile', style: TextStyle(color: C.muted)),
            ));
    return Align(
      alignment: fromGuard ? Alignment.centerLeft : Alignment.centerRight,
      child: Container(
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .8),
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: fromGuard ? C.raised : C.accent.withValues(alpha: .16),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: C.line),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(head, style: const TextStyle(color: C.muted, fontSize: 12)),
          if (photo.isNotEmpty) ...[
            const SizedBox(height: 6),
            GestureDetector(
              onTap: () => Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => Scaffold(
                    appBar: AppBar(title: Text(site.isEmpty ? 'Foto dal posto' : 'Foto da $site')),
                    body: InteractiveViewer(child: Center(child: image(fit: BoxFit.contain))),
                  ),
                ),
              ),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: SizedBox(width: 260, height: 180, child: image()),
              ),
            ),
          ],
          if (text.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(text, style: const TextStyle(color: C.ink, fontSize: 15)),
          ],
          if (status.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(status, style: const TextStyle(color: C.muted, fontSize: 12)),
          ],
        ]),
      ),
    );
  }
}
