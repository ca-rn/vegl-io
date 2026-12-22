// Pezzi comuni alle schermate: titoli di sezione, righe con icona, liste vuote, contatti, mappa.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api.dart';
import '../theme.dart';

class Section extends StatelessWidget {
  const Section(this.title, {super.key, this.trailing});
  final String title;
  final Widget? trailing;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(18, 22, 12, 8),
        child: Row(children: [
          Expanded(
              child: Text(title, style: const TextStyle(color: C.accent, fontWeight: FontWeight.w600, fontSize: 15))),
          if (trailing != null) trailing!,
        ]),
      );
}

class Line extends StatelessWidget {
  const Line(this.icon, this.text, {super.key, this.selectable = false, this.color});
  final IconData icon;
  final String text;
  final bool selectable;
  final Color? color;
  @override
  Widget build(BuildContext context) {
    if (text.trim().isEmpty) return const SizedBox.shrink();
    final style = color == null ? null : TextStyle(color: color);
    return Padding(
      padding: const EdgeInsets.fromLTRB(18, 0, 18, 8),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 18, color: color ?? C.muted),
        const SizedBox(width: 10),
        Expanded(child: selectable ? SelectableText(text, style: style) : Text(text, style: style)),
      ]),
    );
  }
}

class Empty extends StatelessWidget {
  const Empty({super.key, required this.icon, required this.title, required this.text, this.action});
  final IconData icon;
  final String title;
  final String text;
  final Widget? action;

  @override
  Widget build(BuildContext context) => ListView(children: [
        const SizedBox(height: 80),
        Icon(icon, size: 48, color: C.muted),
        const SizedBox(height: 12),
        Text(title, textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 4),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 24),
          child: Text(text, textAlign: TextAlign.center, style: const TextStyle(color: C.muted)),
        ),
        if (action != null) ...[const SizedBox(height: 16), Center(child: action)],
      ]);
}

/// Etichetta colorata piccola (stato di una guardia, di un intervento, di un ricevitore).
class Pill extends StatelessWidget {
  const Pill(this.text, this.color, {super.key});
  final String text;
  final Color color;
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
        decoration: BoxDecoration(
          color: color.withValues(alpha: .14),
          border: Border.all(color: color.withValues(alpha: .5)),
          borderRadius: BorderRadius.circular(20),
        ),
        child: Text(text, style: TextStyle(color: color, fontSize: 12, fontWeight: FontWeight.w600)),
      );
}

/// Messaggio d'errore leggibile: «la centrale va aggiornata» quando la funzione non esiste ancora.
String errorText(Object e) {
  if (e is ApiError && e.status == 404) return 'Funzione non disponibile: aggiorna la centrale all\'ultima versione.';
  if (e is ApiError && e.status == 403) return 'Il tuo gruppo non ha il permesso per questa parte.';
  return '$e';
}

class ErrorBox extends StatelessWidget {
  const ErrorBox(this.error, {super.key, this.onRetry});
  final Object error;
  final VoidCallback? onRetry;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.all(16),
        child: Row(children: [
          const Icon(Icons.error_outline, color: C.alarm),
          const SizedBox(width: 10),
          Expanded(child: Text(errorText(error), style: const TextStyle(color: C.alarm))),
          if (onRetry != null) TextButton(onPressed: onRetry, child: const Text('Riprova')),
        ]),
      );
}

Future<void> copyText(BuildContext context, String text, String what) async {
  await Clipboard.setData(ClipboardData(text: text));
  if (context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$what copiato'), duration: const Duration(seconds: 2)));
  }
}

Future<void> openLink(BuildContext context, Uri uri) async {
  bool ok = false;
  try {
    ok = await launchUrl(uri, mode: LaunchMode.externalApplication);
  } catch (_) {}
  if (!ok && context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Nessuna app per aprirlo su questo dispositivo')));
  }
}

/// Mappa: con le coordinate se ci sono, altrimenti cercando l'indirizzo.
Uri mapUri({double? lat, double? lon, String query = ''}) => lat != null && lon != null
    ? Uri.https('www.google.com', '/maps/search/', {'api': '1', 'query': '$lat,$lon'})
    : Uri.https('www.google.com', '/maps/search/', {'api': '1', 'query': query});

/// Un numero di telefono: chiama (dove si può) o copia.
class PhoneLine extends StatelessWidget {
  const PhoneLine(this.label, this.phone, {super.key, this.sub = ''});
  final String label;
  final String phone;
  final String sub;

  @override
  Widget build(BuildContext context) {
    final p = phone.trim();
    return ListTile(
      dense: true,
      contentPadding: const EdgeInsets.fromLTRB(18, 0, 6, 0),
      leading: const Icon(Icons.call_outlined, color: C.muted, size: 20),
      title: Text(label.isEmpty ? p : label),
      subtitle: Text([if (label.isNotEmpty) p, if (sub.isNotEmpty) sub].join(' · ')),
      trailing: p.isEmpty
          ? null
          : Row(mainAxisSize: MainAxisSize.min, children: [
              IconButton(
                  tooltip: 'Copia il numero',
                  icon: const Icon(Icons.copy_outlined, size: 20),
                  onPressed: () => copyText(context, p, 'Numero')),
              IconButton(
                  tooltip: 'Chiama',
                  icon: const Icon(Icons.phone_forwarded_outlined, color: C.ok),
                  onPressed: () => openLink(context, Uri(scheme: 'tel', path: p.replaceAll(RegExp(r'[^0-9+]'), '')))),
            ]),
    );
  }
}

/// Rubrica del cliente (campo «contact_list» della centrale).
List<Widget> contactLines(Map<String, dynamic>? customer) {
  final list = ((customer?['contact_list'] as List?) ?? const []).whereType<Map>();
  return [
    for (final ct in list) ...[
      PhoneLine('${ct['name'] ?? ''}', '${ct['phone'] ?? ''}',
          sub: [ct['role'], ct['notes']].where((s) => s != null && '$s'.trim().isNotEmpty).join(' · ')),
      if ('${ct['phone2'] ?? ''}'.trim().isNotEmpty) PhoneLine('${ct['name'] ?? ''} (altro numero)', '${ct['phone2']}'),
    ],
  ];
}

DateTime? when(Object? v) => v == null ? null : DateTime.tryParse('$v')?.toLocal();

double? numOf(Object? v) => v is num ? v.toDouble() : double.tryParse('${v ?? ''}');
