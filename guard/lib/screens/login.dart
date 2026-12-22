import 'package:flutter/material.dart';

import 'package:veglio_core/api.dart';
import 'package:veglio_core/theme.dart';

import '../model.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.g});
  final Guard g;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  late final _server = TextEditingController(text: widget.g.saved?.server.authority ?? '');
  late final _user = TextEditingController(text: widget.g.saved?.username ?? '');
  final _pass = TextEditingController();
  final _code = TextEditingController();
  String? _ticket;
  String? _error;
  String? _info;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _info = widget.g.loginMessage;
  }

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_ticket == null) {
        final step = await widget.g.login(_server.text, _user.text, _pass.text);
        if (step.needCode) {
          setState(() {
            _ticket = step.ticket;
            _info = 'Scrivi il codice dell\'app di autenticazione (o un codice di recupero).';
          });
        } else if (step.needSetup) {
          setState(() => _error = 'Il tuo gruppo richiede la doppia verifica. Attivala prima dal sito della centrale '
              '(Profilo → Doppia verifica), poi accedi da qui.');
        }
      } else {
        await widget.g.confirmCode(_ticket!, _code.text);
      }
      _pass.clear();
    } on ApiError catch (e) {
      setState(() {
        _error = e.message;
        // il biglietto dell'accesso è legato all'indirizzo di rete: se scade si riparte dalla password
        if (e.status == 401 && _ticket != null && e.message.contains('scaduta')) _ticket = null;
        if (e.status == 429) _ticket = null;
      });
    } catch (e) {
      setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final codeStep = _ticket != null;
    return Scaffold(
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 400),
            child: AutofillGroup(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(children: [
                    Image.asset('assets/icon.png', width: 44, height: 44),
                    const SizedBox(width: 12),
                    const Text.rich(TextSpan(children: [
                      TextSpan(text: 'Vegl-', style: TextStyle(color: C.ink)),
                      TextSpan(text: 'IO', style: TextStyle(color: C.accent, fontWeight: FontWeight.w700)),
                      TextSpan(text: ' Guardie', style: TextStyle(color: C.muted, fontWeight: FontWeight.w400)),
                    ]), style: TextStyle(fontSize: 30, fontWeight: FontWeight.w600)),
                  ]),
                  const SizedBox(height: 6),
                  const Text('App delle guardie: servizio, interventi e giri ronda', style: TextStyle(color: C.muted)),
                  const SizedBox(height: 28),
                  if (!codeStep) ...[
                    TextField(
                      controller: _server,
                      enabled: !_busy,
                      keyboardType: TextInputType.url,
                      autocorrect: false,
                      decoration: const InputDecoration(
                          labelText: 'Indirizzo della centrale', hintText: 'centrale.miodominio.it'),
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _user,
                      enabled: !_busy,
                      autocorrect: false,
                      autofillHints: const [AutofillHints.username],
                      decoration: const InputDecoration(labelText: 'Nome utente'),
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _pass,
                      enabled: !_busy,
                      obscureText: true,
                      autofillHints: const [AutofillHints.password],
                      onSubmitted: (_) => _submit(),
                      decoration: const InputDecoration(labelText: 'Password'),
                    ),
                  ] else
                    TextField(
                      controller: _code,
                      enabled: !_busy,
                      autofocus: true,
                      keyboardType: TextInputType.number,
                      autofillHints: const [AutofillHints.oneTimeCode],
                      onSubmitted: (_) => _submit(),
                      style: const TextStyle(fontSize: 22, letterSpacing: 4),
                      decoration: const InputDecoration(labelText: 'Codice di verifica'),
                    ),
                  if (_info != null) ...[
                    const SizedBox(height: 14),
                    Text(_info!, style: const TextStyle(color: C.accent)),
                  ],
                  if (_error != null) ...[
                    const SizedBox(height: 14),
                    Text(_error!, style: const TextStyle(color: C.alarm)),
                  ],
                  const SizedBox(height: 22),
                  FilledButton(
                    onPressed: _busy ? null : _submit,
                    style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(48)),
                    child: _busy
                        ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                        : Text(codeStep ? 'Conferma il codice' : 'Accedi'),
                  ),
                  if (codeStep)
                    TextButton(
                      onPressed: _busy ? null : () => setState(() => _ticket = null),
                      child: const Text('Torna alla password'),
                    ),
                  const SizedBox(height: 18),
                  const Text(
                    'La password non viene salvata: l\'app conserva solo la sessione, protetta dal sistema.',
                    style: TextStyle(color: C.muted, fontSize: 12.5),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
