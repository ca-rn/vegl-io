// Colori della sala operativa (gli stessi della pagina web, tema scuro).
import 'package:flutter/material.dart';

class C {
  static const bg = Color(0xFF0B1117);
  static const panel = Color(0xFF111922);
  static const raised = Color(0xFF16202A);
  static const line = Color(0xFF213040);
  static const text = Color(0xFFC9D4DD);
  static const ink = Color(0xFFEEF3F6);
  static const muted = Color(0xFF7D8D9A);
  static const accent = Color(0xFF5CC8E0);
  static const ok = Color(0xFF3FCB8A);
  static const warn = Color(0xFFF0A94B);

  static const alarm = Color(0xFFFF4D5A);
  static const fire = Color(0xFFFF7A1F);
  static const panic = Color(0xFFFF5FB0);
  static const tamper = Color(0xFFB48CFF);
  static const schedule = Color(0xFFF0A94B);
  static const fault = Color(0xFFE8C547);

  static Color forCategory(String c) => switch (c) {
        'alarm' => alarm,
        'fire' => fire,
        'panic' => panic,
        'tamper' => tamper,
        'schedule' => schedule,
        'fault' => fault,
        'restore' => ok,
        'arm' => accent,
        'disarm' => const Color(0xFF8FA3B3),
        _ => muted,
      };

  static Color forPlant(String state) => switch (state) {
        'online' => ok,
        'offline' => alarm,
        _ => muted,
      };
}

ThemeData buildTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: C.accent,
    brightness: Brightness.dark,
    surface: C.panel,
    primary: C.accent,
    onPrimary: const Color(0xFF04212A),
    error: C.alarm,
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: C.bg,
    dividerColor: C.line,
    appBarTheme: const AppBarTheme(
      backgroundColor: C.bg,
      foregroundColor: C.ink,
      elevation: 0,
      scrolledUnderElevation: 0,
      titleTextStyle: TextStyle(fontSize: 19, fontWeight: FontWeight.w600, color: C.ink, letterSpacing: .2),
    ),
    cardTheme: const CardThemeData(color: C.panel, elevation: 0, margin: EdgeInsets.zero),
    navigationBarTheme: const NavigationBarThemeData(backgroundColor: C.panel, indicatorColor: Color(0xFF11303A)),
    navigationRailTheme: const NavigationRailThemeData(
        backgroundColor: Color(0xFF0D141B), indicatorColor: Color(0xFF11303A)),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: const Color(0xFF0D141B),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: const BorderSide(color: C.line)),
      enabledBorder:
          OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: const BorderSide(color: C.line)),
    ),
    textTheme: const TextTheme(
      bodyMedium: TextStyle(color: C.text, fontSize: 14.5, height: 1.35),
      bodySmall: TextStyle(color: C.muted, fontSize: 12.5),
      titleMedium: TextStyle(color: C.ink, fontWeight: FontWeight.w600, fontSize: 16),
    ),
  );
}
