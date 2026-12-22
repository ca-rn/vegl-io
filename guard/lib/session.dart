// Sessione salvata in modo protetto (portachiavi di Android). La password non viene mai salvata.
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:veglio_core/api.dart';

const agent = 'Vegl-IO Guardie (android)';

class Saved {
  const Saved(this.server, this.cookie, this.username);
  final Uri server;
  final String? cookie;
  final String username;

  /// Separa i dati sul telefono per centrale e utente.
  String get scope => '${server.authority}|$username';
  Api api() => Api(server, cookie: cookie, agent: agent);
}

class SessionStore {
  static const _s = FlutterSecureStorage(aOptions: AndroidOptions(encryptedSharedPreferences: true));

  static Future<Saved?> load() async {
    try {
      final server = await _s.read(key: 'server');
      if (server == null || server.isEmpty) return null;
      return Saved(Uri.parse(server), await _s.read(key: 'cookie'), await _s.read(key: 'username') ?? '');
    } catch (e) {
      debugPrint('sessione salvata non leggibile: $e');
      return null;
    }
  }

  static Future<void> save(Uri server, String? cookie, String username) async {
    try {
      await _s.write(key: 'server', value: server.toString());
      await _s.write(key: 'username', value: username);
      if (cookie == null) {
        await _s.delete(key: 'cookie');
      } else {
        await _s.write(key: 'cookie', value: cookie);
      }
    } catch (e) {
      debugPrint('sessione non salvata: $e');
    }
  }

  static Future<void> forgetCookie() async {
    try {
      await _s.delete(key: 'cookie');
    } catch (e) {
      debugPrint('sessione non cancellata: $e');
    }
  }
}
