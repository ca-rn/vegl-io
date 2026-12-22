// Rapporto di fine intervento: frasi pronte da toccare, due parole in più se servono,
// poi la firma della guardia col dito. Restituisce il testo e la firma (PNG in base64).
import 'dart:convert';
import 'dart:ui' as ui;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:veglio_core/theme.dart';

import 'widgets.dart';

class ReportResult {
  const ReportResult(this.text, this.signature);
  final String text;
  final String signature;
}

class ReportScreen extends StatefulWidget {
  const ReportScreen({super.key, required this.place, required this.choices, required this.signer});
  final String place;
  final List<String> choices;
  final String signer;

  @override
  State<ReportScreen> createState() => _ReportScreenState();
}

class _ReportScreenState extends State<ReportScreen> {
  final _picked = <String>[];
  final _text = TextEditingController();
  final _strokes = <List<Offset>>[];
  bool _saving = false;

  bool get _hasText => _picked.isNotEmpty || _text.text.trim().isNotEmpty;
  bool get _hasSignature => _strokes.any((s) => s.length > 1);

  String get _report => [..._picked, if (_text.text.trim().isNotEmpty) _text.text.trim()].join('. ');

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  Future<void> _done() async {
    if (!_hasText || !_hasSignature || _saving) return;
    setState(() => _saving = true);
    try {
      final png = await _signaturePng();
      if (!mounted) return;
      Navigator.pop(context, ReportResult(_report, base64Encode(png)));
    } catch (_) {
      if (mounted) {
        setState(() => _saving = false);
        await info(context, 'Firma non salvata: riprova a firmare.');
      }
    }
  }

  /// La firma come immagine: tratto scuro su fondo bianco, piccola (pochi KB).
  Future<List<int>> _signaturePng() async {
    const w = 600.0, h = 240.0;
    final size = _padSize ?? const Size(w, h);
    final rec = ui.PictureRecorder();
    final canvas = Canvas(rec, const Rect.fromLTWH(0, 0, w, h));
    canvas.drawRect(const Rect.fromLTWH(0, 0, w, h), Paint()..color = Colors.white);
    canvas.scale(w / size.width, h / size.height);
    _SignaturePainter.paintStrokes(canvas, _strokes, Colors.black);
    final img = await rec.endRecording().toImage(w.toInt(), h.toInt());
    final data = await img.toByteData(format: ui.ImageByteFormat.png);
    if (data == null) throw StateError('firma');
    return data.buffer.asUint8List();
  }

  Size? _padSize;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Rapporto dell\'intervento')),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 32),
        children: [
          Text(widget.place, style: const TextStyle(color: C.ink, fontSize: 17)),
          if (widget.choices.isNotEmpty) ...[
            const Section('Cosa hai trovato e fatto'),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final c in widget.choices)
                  FilterChip(
                    label: Text(c),
                    selected: _picked.contains(c),
                    onSelected: (on) => setState(() => on ? _picked.add(c) : _picked.remove(c)),
                  ),
              ],
            ),
          ],
          const Section('Altro da dire'),
          TextField(
            controller: _text,
            minLines: 2,
            maxLines: 6,
            maxLength: 1500,
            textCapitalization: TextCapitalization.sentences,
            onChanged: (_) => setState(() {}),
            decoration: const InputDecoration(hintText: 'Facoltativo se hai scelto le frasi sopra'),
          ),
          const Section('Firma'),
          Text('Firma col dito: ${widget.signer}', style: const TextStyle(color: C.muted)),
          const SizedBox(height: 8),
          AspectRatio(
            aspectRatio: 2.5,
            child: LayoutBuilder(builder: (context, box) {
              _padSize = Size(box.maxWidth, box.maxHeight);
              return ClipRRect(
                borderRadius: BorderRadius.circular(10),
                // il riquadro si prende subito il dito: dentro si disegna, la pagina non scorre
                child: RawGestureDetector(
                  gestures: {
                    EagerGestureRecognizer: GestureRecognizerFactoryWithHandlers<EagerGestureRecognizer>(
                        EagerGestureRecognizer.new, (_) {}),
                  },
                  child: Listener(
                    onPointerDown: (e) => setState(() => _strokes.add([e.localPosition])),
                    onPointerMove: (e) {
                      if (_strokes.isNotEmpty) setState(() => _strokes.last.add(e.localPosition));
                    },
                    child: CustomPaint(
                      painter: _SignaturePainter(_strokes),
                      child: const SizedBox.expand(),
                    ),
                  ),
                ),
              );
            }),
          ),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              onPressed: _strokes.isEmpty ? null : () => setState(_strokes.clear),
              icon: const Icon(Icons.refresh),
              label: const Text('Rifai la firma'),
            ),
          ),
          const SizedBox(height: 8),
          FilledButton.icon(
            onPressed: _hasText && _hasSignature && !_saving ? _done : null,
            icon: const Icon(Icons.assignment_turned_in),
            label: Text(!_hasText
                ? 'Scegli o scrivi cosa hai trovato'
                : !_hasSignature
                    ? 'Manca la firma'
                    : 'Firma e concludi'),
            style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(56), textStyle: const TextStyle(fontSize: 17)),
          ),
        ],
      ),
    );
  }
}

class _SignaturePainter extends CustomPainter {
  _SignaturePainter(this.strokes);
  final List<List<Offset>> strokes;

  static void paintStrokes(Canvas canvas, List<List<Offset>> strokes, Color color) {
    final p = Paint()
      ..color = color
      ..strokeWidth = 3
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round
      ..style = PaintingStyle.stroke;
    for (final s in strokes) {
      if (s.length == 1) {
        canvas.drawCircle(s.first, 1.5, p..style = PaintingStyle.fill);
        p.style = PaintingStyle.stroke;
        continue;
      }
      final path = Path()..moveTo(s.first.dx, s.first.dy);
      for (final o in s.skip(1)) {
        path.lineTo(o.dx, o.dy);
      }
      canvas.drawPath(path, p);
    }
  }

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(Offset.zero & size, Paint()..color = Colors.white);
    paintStrokes(canvas, strokes, Colors.black);
  }

  @override
  bool shouldRepaint(_SignaturePainter old) => true;
}
