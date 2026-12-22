// Parti delle schermate provate senza centrale: stati in parole e impaginazione su telefono piccolo e su PC.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:veglio/screens/common.dart';
import 'package:veglio/screens/dispatch.dart';
import 'package:veglio/screens/guards.dart';
import 'package:veglio/theme.dart';

void main() {
  group('stato della guardia', () {
    test('fuori servizio', () => expect(guardStatus({'shift': null}).$1, 'Fuori servizio'));
    test('libera', () => expect(guardStatus({'shift': {'started_at': '2026-01-01T08:00:00Z'}, 'jobs': []}).$1, 'In servizio, libera'));
    test('intervento non accettato prima del giro', () {
      final s = guardStatus({
        'shift': {},
        'jobs': [
          {'site': 'Banca', 'accepted_at': null},
        ],
        'run': {'round_name': 'Giro A', 'done': 1, 'points': 4},
      });
      expect(s.$1, 'Intervento a Banca: non ha ancora accettato');
      expect(s.$2, C.alarm);
    });
    test('in giro', () => expect(guardStatus({'shift': {}, 'jobs': [], 'run': {'round_name': 'Giro A', 'done': 1, 'points': 4}}).$1,
        'In giro ronda: Giro A (1/4)'));
  });

  group('stato dell\'intervento', () {
    test('guardia con app non ancora accettato', () => expect(dispatchState({'guard_id': 3}).$1, 'Non ancora accettato'));
    test('pattuglia senza app in viaggio', () => expect(dispatchState({'guard_id': null}).$1, 'In viaggio'));
    test('sul posto', () => expect(dispatchState({'arrived_at': 'x'}).$1, 'Sul posto'));
    test('concluso vince su tutto', () => expect(dispatchState({'arrived_at': 'x', 'ended_at': 'y'}).$1, 'Concluso'));
  });

  final dispatch = {
    'id': 1,
    'patrol': 'Marco Fabbri, guardia giurata con un nome molto lungo',
    'guard_id': 3,
    'sent_at': '2026-01-01T08:00:00Z',
    'sent_by': 'operatore.notte',
    'accepted_at': '2026-01-01T08:01:00Z',
    'report': '',
  };
  final customer = {
    'contact_list': [
      {'name': 'Mario Rossi', 'role': 'titolare', 'phone': '+39 333 1234567', 'phone2': '0541 123456', 'notes': 'chiamare per primo'},
    ],
  };

  for (final size in const [Size(320, 640), Size(1280, 800)]) {
    testWidgets('scheda intervento e rubrica senza sbordare a ${size.width.toInt()}×${size.height.toInt()}', (t) async {
      t.view.physicalSize = size;
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      await t.pumpWidget(MaterialApp(
        theme: buildTheme(),
        home: Scaffold(
          body: SingleChildScrollView(child: Column(children: [
            const Section('Intervento sul posto'),
            DispatchCard(d: dispatch, canAct: true, onArrive: () {}, onEnd: () {}),
            ...contactLines(customer),
          ])),
        ),
      ));
      expect(find.text('Segna arrivata'), findsOneWidget);
      expect(find.text('Concludi al posto della guardia'), findsOneWidget);
      expect(find.byTooltip('Chiama'), findsNWidgets(2));
      expect(t.takeException(), isNull);
    });
  }
}
