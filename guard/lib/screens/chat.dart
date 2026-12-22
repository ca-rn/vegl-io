// Chat con la sala: messaggi in tempo reale e foto dal posto. Senza rete i messaggi restano sul
// telefono («In invio») e partono appena torna la connessione.
import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:veglio_core/models.dart' show hm;
import 'package:veglio_core/theme.dart';

import '../core/view.dart';
import '../model.dart';
import 'widgets.dart';

/// Scatta una foto per [j] e la mette in coda, con una nota facoltativa.
Future<void> takePhoto(BuildContext context, Guard g, Job j) async {
  await g.photoFor(j);
  XFile? x;
  try {
    // ridotta prima dell'invio: si vede bene ed è leggera anche con poca rete
    x = await ImagePicker().pickImage(source: ImageSource.camera, maxWidth: 1600, maxHeight: 1600, imageQuality: 75);
  } catch (e) {
    if (context.mounted) {
      await info(context, 'La fotocamera non si apre. Controlla in Impostazioni → App → Vegl-IO Guardie → '
          'Autorizzazioni che la fotocamera sia permessa.');
    }
    return;
  }
  if (x == null || !context.mounted) return;
  final note = await askText(context, 'Foto per la centrale', 'Cosa mostra (facoltativo)', 'Manda la foto');
  if (note == null) return;
  await g.sendPhoto(j, x.path, note);
  if (context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Foto in invio alla centrale')));
  }
}

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.g});
  final Guard g;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _text = TextEditingController();
  Timer? _poll;

  Guard get g => widget.g;

  @override
  void initState() {
    super.initState();
    g.addListener(_onModel);
    unawaited(g.loadChat().then((_) => g.readChat()));
    // il servizio porta i messaggi in tempo reale; questo serve anche fuori servizio
    _poll = Timer.periodic(const Duration(seconds: 4), (_) => unawaited(g.loadChat()));
  }

  void _onModel() {
    if (g.chatUnread > 0) unawaited(g.readChat());
  }

  @override
  void dispose() {
    _poll?.cancel();
    g.removeListener(_onModel);
    _text.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final t = _text.text.trim();
    if (t.isEmpty) return;
    _text.clear();
    await g.sendChat(t, jobId: g.photoJob?.id);
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: g,
      builder: (context, _) {
        final list = g.chat.reversed.toList();
        final job = g.photoJob;
        return Scaffold(
          appBar: AppBar(title: const Text('Chat con la centrale')),
          body: SafeArea(
            child: Column(children: [
              if (g.chatRejected > 0)
                Padding(
                  padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
                  child: Notice(
                    text: '${g.chatRejected} non accettati dalla centrale (il motivo è sotto ciascuno). Tocca per toglierli.',
                    color: C.alarm,
                    onTap: () => g.clearChatRejected(),
                  ),
                ),
              Expanded(
                child: list.isEmpty
                    ? const Center(
                        child: Padding(
                          padding: EdgeInsets.all(24),
                          child: Text('Nessun messaggio. Scrivi alla sala qui sotto: ti risponde l\'operatore di turno.',
                              textAlign: TextAlign.center, style: TextStyle(color: C.muted)),
                        ),
                      )
                    : ListView.builder(
                        reverse: true,
                        padding: const EdgeInsets.fromLTRB(12, 12, 12, 8),
                        itemCount: list.length,
                        itemBuilder: (_, i) => _Bubble(g: g, m: list[i]),
                      ),
              ),
              const Divider(height: 1),
              Padding(
                padding: const EdgeInsets.fromLTRB(4, 6, 8, 6),
                child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                  IconButton(
                    tooltip: job == null ? 'Le foto si mandano durante un intervento accettato' : 'Manda una foto',
                    icon: const Icon(Icons.photo_camera_outlined),
                    onPressed: job == null ? null : () => takePhoto(context, g, job),
                  ),
                  Expanded(
                    child: TextField(
                      controller: _text,
                      minLines: 1,
                      maxLines: 5,
                      maxLength: 2000,
                      textCapitalization: TextCapitalization.sentences,
                      decoration: const InputDecoration(hintText: 'Scrivi alla centrale', counterText: ''),
                      onSubmitted: (_) => _send(),
                    ),
                  ),
                  const SizedBox(width: 6),
                  IconButton.filled(tooltip: 'Manda', icon: const Icon(Icons.send), onPressed: _send),
                ]),
              ),
            ]),
          ),
        );
      },
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.g, required this.m});
  final Guard g;
  final ChatMsg m;

  @override
  Widget build(BuildContext context) {
    final mine = m.mine;
    final status = m.error != null
        ? 'Non accettato: ${m.error}'
        : m.pending
            ? 'In invio…'
            : mine
                ? (m.read ? 'Letto' : 'Arrivato')
                : '';
    final head = [if (!mine && m.author.isNotEmpty) m.author, hm(m.at), if (m.site.isNotEmpty) m.site].join(' · ');
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .8),
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: mine ? C.accent.withValues(alpha: .16) : C.raised,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: m.error != null ? C.alarm : C.line),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(head, style: const TextStyle(color: C.muted, fontSize: 12)),
          if (m.hasPhoto) ...[
            const SizedBox(height: 6),
            _Photo(g: g, m: m),
          ],
          if (m.text.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(m.text, style: const TextStyle(color: C.ink, fontSize: 15.5)),
          ],
          if (status.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(status, style: TextStyle(color: m.error != null ? C.alarm : C.muted, fontSize: 12)),
          ],
        ]),
      ),
    );
  }
}

class _Photo extends StatelessWidget {
  const _Photo({required this.g, required this.m});
  final Guard g;
  final ChatMsg m;

  Widget _image({BoxFit fit = BoxFit.cover}) {
    final api = g.api;
    if (m.localFile.isNotEmpty) return Image.file(File(m.localFile), fit: fit);
    if (api == null) return const SizedBox.shrink();
    return Image.network(api.url(m.photo).toString(),
        headers: api.headers,
        fit: fit,
        errorBuilder: (context, error, stack) => const Padding(
              padding: EdgeInsets.all(12),
              child: Text('Foto non disponibile', style: TextStyle(color: C.muted)),
            ));
  }

  @override
  Widget build(BuildContext context) => GestureDetector(
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(
            builder: (_) => Scaffold(
              appBar: AppBar(title: const Text('Foto')),
              body: InteractiveViewer(child: Center(child: _image(fit: BoxFit.contain))),
            ),
          ),
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: SizedBox(width: 220, height: 160, child: _image()),
        ),
      );
}
