import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:veglio_core/models.dart' show hm;
import 'package:veglio_core/theme.dart';

import '../model.dart';
import 'widgets.dart';

class RunScreen extends StatelessWidget {
  const RunScreen({super.key, required this.g});
  final Guard g;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: g,
      builder: (context, _) {
        final v = g.view, run = g.view?.run;
        if (v == null || run == null) {
          return Scaffold(
            appBar: AppBar(title: const Text('Giro')),
            body: const Center(child: Text('Nessun giro in corso.')),
          );
        }
        final points = v.roundById(run.roundId)?.points ?? const [];
        final done = run.donePoints;
        final total = points.length;
        return Scaffold(
          appBar: AppBar(title: Text(run.roundName)),
          body: ListView(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 120),
            children: [
              Text('Iniziato alle ${hm(run.startedAt)} · ${done.length} di $total punti',
                  style: const TextStyle(color: C.muted)),
              if (run.pending)
                const Padding(
                  padding: EdgeInsets.only(top: 4),
                  child: Text('Senza rete: i passaggi partono appena torna la connessione.',
                      style: TextStyle(color: C.warn)),
                ),
              const SizedBox(height: 10),
              LinearProgressIndicator(value: total == 0 ? 0 : done.length / total, minHeight: 8),
              const SizedBox(height: 8),
              for (final p in points)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(done.contains(p.id) ? Icons.check_circle : Icons.radio_button_unchecked,
                      color: done.contains(p.id) ? C.ok : C.muted),
                  title: Text('${p.position + 1}. ${p.name}',
                      style: TextStyle(color: done.contains(p.id) ? C.muted : C.ink)),
                  subtitle: p.notes.isEmpty ? null : Text(p.notes),
                ),
              const SizedBox(height: 16),
              OutlinedButton.icon(
                onPressed: () => _end(context, total - done.length),
                icon: const Icon(Icons.flag),
                label: const Text('Finisci il giro'),
                style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(48)),
              ),
            ],
          ),
          floatingActionButtonLocation: FloatingActionButtonLocation.centerFloat,
          floatingActionButton: done.length < total
              ? FloatingActionButton.extended(
                  onPressed: () => _scan(context),
                  icon: const Icon(Icons.qr_code_scanner),
                  label: const Text('Leggi il QR del punto'),
                )
              : null,
        );
      },
    );
  }

  Future<void> _scan(BuildContext context) async {
    final code = await Navigator.push<String>(context, MaterialPageRoute(builder: (_) => const ScanScreen()));
    if (code == null || !context.mounted) return;
    final (ok, msg) = await g.scan(code);
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(msg),
      backgroundColor: ok ? C.ok : C.alarm,
      duration: const Duration(seconds: 3),
    ));
  }

  Future<void> _end(BuildContext context, int missing) async {
    final note = await askText(
      context,
      missing > 0 ? 'Mancano $missing punti' : 'Fine del giro',
      missing > 0 ? 'Perché non hai fatto tutti i punti?' : 'Note (facoltative): cosa hai notato',
      'Finisci il giro',
      required: missing > 0,
    );
    if (note == null) return;
    await g.endRun(note);
    if (context.mounted) Navigator.pop(context);
  }
}

/// Lettore dei QR: restituisce il testo del primo QR letto.
class ScanScreen extends StatefulWidget {
  const ScanScreen({super.key});

  @override
  State<ScanScreen> createState() => _ScanScreenState();
}

class _ScanScreenState extends State<ScanScreen> {
  final _c = MobileScannerController(formats: const [BarcodeFormat.qrCode]);
  bool _done = false;

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  void _onDetect(BarcodeCapture cap) {
    if (_done) return;
    final v = cap.barcodes.map((b) => b.rawValue).whereType<String>().where((s) => s.trim().isNotEmpty).firstOrNull;
    if (v == null) return;
    _done = true;
    Navigator.pop(context, v);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      appBar: AppBar(
        title: const Text('Inquadra il QR del punto'),
        backgroundColor: Colors.black,
        actions: [
          ValueListenableBuilder(
            valueListenable: _c,
            builder: (context, state, _) {
              if (!state.isInitialized || !state.isRunning || state.torchState == TorchState.unavailable) {
                return const SizedBox.shrink();
              }
              final on = state.torchState == TorchState.on;
              return IconButton(
                tooltip: on ? 'Spegni la torcia' : 'Accendi la torcia',
                icon: Icon(on ? Icons.flashlight_off : Icons.flashlight_on),
                onPressed: () => _c.toggleTorch(),
              );
            },
          ),
        ],
      ),
      body: MobileScanner(
        controller: _c,
        onDetect: _onDetect,
        errorBuilder: (context, error) => Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(
              error.errorCode == MobileScannerErrorCode.permissionDenied
                  ? 'Serve il permesso della fotocamera: apri Impostazioni → App → Vegl-IO Guardie → Autorizzazioni.'
                  : 'Fotocamera non disponibile: ${error.errorDetails?.message ?? error.errorCode.name}',
              textAlign: TextAlign.center,
              style: const TextStyle(color: Colors.white),
            ),
          ),
        ),
      ),
    );
  }
}
