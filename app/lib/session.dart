// Sessione salvata in modo protetto (portachiavi del sistema). La password non viene mai salvata.
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api.dart';

class Saved {
  const Saved(this.server, this.cookie, this.username);
  final Uri server;
  final String? cookie;
  final String username;
}

class SessionStore {
  static const _s = FlutterSecureStorage(
    aOptions: AndroidOptions(encryptedSharedPreferences: true),
    iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock),
    mOptions: MacOsOptions(accessibility: KeychainAccessibility.first_unlock),
  );

  static String get agent => 'Vegl-IO app (${Platform.operatingSystem})';

  static Future<Saved?> load() async {
    final server = await _s.read(key: 'server');
    if (server == null || server.isEmpty) return null;
    return Saved(Uri.parse(server), await _s.read(key: 'cookie'), await _s.read(key: 'username') ?? '');
  }

  static Future<void> save(Uri server, String? cookie, String username) async {
    await _s.write(key: 'server', value: server.toString());
    await _s.write(key: 'username', value: username);
    if (cookie == null) {
      await _s.delete(key: 'cookie');
    } else {
      await _s.write(key: 'cookie', value: cookie);
    }
  }

  static Future<void> forgetCookie() => _s.delete(key: 'cookie');

  static Api apiFor(Saved s) => Api(s.server, cookie: s.cookie, agent: agent);
}
