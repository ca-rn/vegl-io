// Client della centrale Vegl-IO: le stesse chiamate della pagina web.
// Puro Dart (niente Flutter): lo usano l'interfaccia, il servizio Android e i test di contratto.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'models.dart';

const sessionCookie = 'siaip_session';

/// La sessione non vale più (scaduta, chiusa da un amministratore, password cambiata).
class SessionEnded implements Exception {
  const SessionEnded([this.message = 'Sessione terminata: rifai l\'accesso']);
  final String message;
  @override
  String toString() => message;
}

/// Errore spiegato dal server (testo già in italiano) o di rete.
class ApiError implements Exception {
  const ApiError(this.message, [this.status = 0, this.code = '']);
  final String message;
  final int status;
  final String code;
  @override
  String toString() => message;
}

/// Risposta al primo passo dell'accesso.
class LoginStep {
  LoginStep({this.me, this.ticket, this.needCode = false, this.needSetup = false, this.cookie});
  final Me? me;
  final String? ticket;
  final bool needCode; // serve il codice dell'app di autenticazione
  final bool needSetup; // la doppia verifica va prima attivata dal sito
  final String? cookie;
}

/// Indirizzo inserito dall'utente → origine https://host[:porta] (http solo per indirizzi locali).
Uri normalizeServer(String input) {
  var s = input.trim();
  if (s.isEmpty) throw const ApiError('Scrivi l\'indirizzo della centrale');
  if (!s.contains('://')) s = 'https://$s';
  final u = Uri.tryParse(s);
  if (u == null || u.host.isEmpty || !(u.scheme == 'https' || u.scheme == 'http')) {
    throw const ApiError('Indirizzo non valido: per esempio centrale.miodominio.it');
  }
  if (u.scheme == 'http' && !_isLocal(u.host)) {
    throw const ApiError('Per un indirizzo su internet serve https://');
  }
  return Uri(scheme: u.scheme, host: u.host, port: u.hasPort ? u.port : null);
}

bool _isLocal(String host) {
  if (host == 'localhost') return true;
  final a = InternetAddress.tryParse(host);
  if (a == null) return host.endsWith('.local') || host.endsWith('.lan');
  if (a.isLoopback || a.isLinkLocal) return true;
  final b = a.rawAddress;
  return a.type == InternetAddressType.IPv4 &&
      (b[0] == 10 || (b[0] == 172 && b[1] >= 16 && b[1] < 32) || (b[0] == 192 && b[1] == 168));
}

class Api {
  Api(this.base, {this.cookie, http.Client? client, this.agent = 'Vegl-IO app'})
      : _http = client ?? http.Client();

  final Uri base;
  String? cookie;
  final String agent;
  final http.Client _http;
  static const timeout = Duration(seconds: 20);

  Uri url(String path, [Map<String, String>? query]) =>
      base.replace(path: path, queryParameters: query == null || query.isEmpty ? null : query);

  Uri get wsUrl => base.replace(scheme: base.scheme == 'https' ? 'wss' : 'ws', path: '/ws');

  Map<String, String> get headers => {
        'Accept': 'application/json',
        'User-Agent': agent,
        // la centrale accetta modifiche solo con questa intestazione (protezione CSRF)
        'X-Requested-With': 'siaip',
        if (cookie != null) 'Cookie': '$sessionCookie=$cookie',
      };

  void close() => _http.close();

  /// Richiesta qualsiasi alla centrale (la usa la coda delle azioni fatte senza rete).
  Future<dynamic> send(String method, String path, {Object? body, Map<String, String>? query}) =>
      _send(method, path, body: body, query: query);

  /// Manda dei byte senza modificarli (es. una foto), con un tempo di attesa maggiore.
  Future<dynamic> sendBytes(String path, List<int> bytes, String contentType,
          {Map<String, String>? query, Duration wait = const Duration(seconds: 90)}) =>
      _send('POST', path, query: query, bytes: bytes, contentType: contentType, wait: wait);

  Future<dynamic> _send(String method, String path,
      {Object? body, Map<String, String>? query, List<int>? bytes, String? contentType, Duration? wait}) async {
    final req = http.Request(method, url(path, query))..headers.addAll(headers);
    if (bytes != null) {
      req.headers['Content-Type'] = contentType ?? 'application/octet-stream';
      req.bodyBytes = bytes;
    } else if (body != null) {
      req.headers['Content-Type'] = 'application/json';
      req.body = jsonEncode(body);
    }
    late http.Response r;
    try {
      r = await http.Response.fromStream(await _http.send(req).timeout(wait ?? timeout));
    } on TimeoutException {
      throw const ApiError('La centrale non risponde');
    } on HandshakeException {
      throw const ApiError('Certificato della centrale non valido: collegamento rifiutato');
    } on SocketException {
      throw const ApiError('Centrale non raggiungibile: controlla la connessione');
    } on http.ClientException {
      throw const ApiError('Centrale non raggiungibile: controlla la connessione');
    }
    final fresh = _cookieFrom(r.headers['set-cookie']);
    if (fresh != null) cookie = fresh;
    dynamic data;
    try {
      data = r.body.isEmpty ? null : jsonDecode(utf8.decode(r.bodyBytes));
    } on FormatException {
      data = null;
    }
    if (r.statusCode >= 200 && r.statusCode < 300) return data;
    final msg = data is Map && data['error'] != null ? '${data['error']}' : 'Errore ${r.statusCode}';
    final code = data is Map && data['code'] != null ? '${data['code']}' : '';
    if (r.statusCode == 401 && cookie != null && !path.startsWith('/api/login')) throw SessionEnded(msg);
    throw ApiError(msg, r.statusCode, code);
  }

  static String? _cookieFrom(String? header) {
    if (header == null) return null;
    final m = RegExp('$sessionCookie=([^;,\\s]*)').firstMatch(header);
    if (m == null) return null;
    final v = m.group(1)!;
    return v.isEmpty ? null : v;
  }

  // ---- accesso
  Future<LoginStep> login(String username, String password) async {
    cookie = null;
    final d = await _send('POST', '/api/login', body: {'username': username, 'password': password}) as Map;
    if (d['need_2fa'] == true) return LoginStep(ticket: '${d['ticket']}', needCode: true);
    if (d['setup_2fa'] == true) return LoginStep(needSetup: true);
    return LoginStep(me: Me(d.cast<String, dynamic>()), cookie: cookie);
  }

  Future<LoginStep> loginCode(String ticket, String code) async {
    final d = await _send('POST', '/api/login/2fa', body: {'ticket': ticket, 'code': code}) as Map;
    return LoginStep(me: Me(d.cast<String, dynamic>()), cookie: cookie);
  }

  Future<void> logout() async {
    try {
      await _send('POST', '/api/logout');
    } finally {
      cookie = null;
    }
  }

  Future<Me> me() async => Me((await _send('GET', '/api/me') as Map).cast<String, dynamic>());

  // ---- allarmi ed eventi
  Future<List<AlarmEvent>> events({bool pendingOnly = false, int limit = 200, int? before}) async {
    final rows = await _send('GET', '/api/events', query: {
      'limit': '$limit',
      if (pendingOnly) 'unacked': '1',
      if (before != null) 'before': '$before',
    }) as List;
    return rows.whereType<Map>().map((m) => AlarmEvent(m.cast<String, dynamic>())).toList();
  }

  Future<Map<String, dynamic>> eventDetail(int id) async =>
      (await _send('GET', '/api/events/$id') as Map).cast<String, dynamic>();

  Future<void> take(int id) => _send('POST', '/api/events/$id/take');
  Future<void> note(int id, String text) => _send('POST', '/api/events/$id/notes', body: {'text': text});
  Future<void> closeEvent(int id, String outcome, String note) =>
      _send('POST', '/api/events/$id/close', body: {'outcome': outcome, 'note': note});

  Future<List<Plant>> plants() async {
    final rows = await _send('GET', '/api/accounts') as List;
    return rows.whereType<Map>().map((m) => Plant(m.cast<String, dynamic>())).toList();
  }

  // ---- tempo reale
  /// Apre la connessione in tempo reale. Prima controlla la sessione: se la centrale
  /// risponde 401 lancia [SessionEnded] (il WebSocket non dice perché è stato rifiutato).
  Future<WebSocket> openLive() async {
    await me();
    final ws = await WebSocket.connect(wsUrl.toString(), headers: {
      'User-Agent': agent,
      if (cookie != null) 'Cookie': '$sessionCookie=$cookie',
    }).timeout(timeout);
    ws.pingInterval = const Duration(seconds: 20);
    return ws;
  }
}
