import 'package:flutter_test/flutter_test.dart';
import 'package:veglio/api.dart';
import 'package:veglio/models.dart';

void main() {
  group('indirizzo della centrale', () {
    test('senza schema diventa https', () {
      expect(normalizeServer('centrale.esempio.it').toString(), 'https://centrale.esempio.it');
    });
    test('tiene la porta e toglie il percorso', () {
      expect(normalizeServer('https://centrale.esempio.it:8443/login').toString(), 'https://centrale.esempio.it:8443');
    });
    test('http solo per indirizzi locali', () {
      expect(normalizeServer('http://192.168.1.20:8080').toString(), 'http://192.168.1.20:8080');
      expect(() => normalizeServer('http://centrale.esempio.it'), throwsA(isA<ApiError>()));
    });
    test('vuoto o sbagliato', () {
      expect(() => normalizeServer('  '), throwsA(isA<ApiError>()));
      expect(() => normalizeServer('ftp://x'), throwsA(isA<ApiError>()));
    });
  });

  group('eventi', () {
    test('allarme da gestire', () {
      final e = AlarmEvent({'id': 5, 'category': 'alarm', 'acked_at': null, 'in_test': 0, 'zone': '3', 'zone_name': 'Ingresso'});
      expect(e.pending, isTrue);
      expect(e.whereText, 'Zona 3 Ingresso');
      expect(e.site, 'Impianto ');
    });
    test('chiuso, in test o informativo non suona', () {
      expect(AlarmEvent({'category': 'alarm', 'acked_at': '2026-01-01T00:00:00+00:00'}).pending, isFalse);
      expect(AlarmEvent({'category': 'fire', 'in_test': 1}).pending, isFalse);
      expect(AlarmEvent({'category': 'arm'}).pending, isFalse);
    });
    test('la chiusura in blocco non è tra gli esiti', () {
      expect(outcomes.containsKey('bulk'), isFalse);
    });
  });
}
