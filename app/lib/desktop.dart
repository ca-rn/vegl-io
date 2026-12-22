// PC e Mac: chiudendo la finestra l'app resta accanto all'orologio e continua a ricevere
// gli allarmi; al primo allarme nuovo la finestra torna in primo piano.
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:tray_manager/tray_manager.dart';
import 'package:window_manager/window_manager.dart';

class Desktop with WindowListener, TrayListener {
  Desktop._();
  static final Desktop instance = Desktop._();
  static bool get supported => Platform.isWindows || Platform.isMacOS || Platform.isLinux;

  bool _quitting = false;

  Future<void> init() async {
    if (!supported) return;
    await windowManager.ensureInitialized();
    await windowManager.waitUntilReadyToShow(
      const WindowOptions(
        title: 'Vegl-IO',
        size: Size(1180, 780),
        minimumSize: Size(420, 560),
        center: true,
        backgroundColor: Color(0xFF0B1117),
      ),
      () async {
        await windowManager.show();
        await windowManager.focus();
      },
    );
    await windowManager.setPreventClose(true);
    windowManager.addListener(this);
    try {
      await trayManager.setIcon(Platform.isWindows ? 'assets/tray.ico' : 'assets/tray.png');
      await trayManager.setToolTip('Vegl-IO');
      await trayManager.setContextMenu(Menu(items: [
        MenuItem(key: 'apri', label: 'Apri Vegl-IO'),
        MenuItem.separator(),
        MenuItem(key: 'esci', label: 'Esci (non ricevi più gli allarmi)'),
      ]));
      trayManager.addListener(this);
    } catch (e) {
      debugPrint('icona vicino all\'orologio non disponibile: $e');
      await windowManager.setPreventClose(false);
    }
  }

  Future<void> bringToFront() async {
    if (!supported) return;
    if (await windowManager.isMinimized()) await windowManager.restore();
    await windowManager.show();
    await windowManager.focus();
  }

  @override
  void onWindowClose() async {
    if (_quitting) return;
    await windowManager.hide();
  }

  @override
  void onTrayIconMouseDown() => bringToFront();

  @override
  void onTrayIconRightMouseDown() => trayManager.popUpContextMenu();

  @override
  void onTrayMenuItemClick(MenuItem menuItem) async {
    if (menuItem.key == 'apri') {
      await bringToFront();
    } else if (menuItem.key == 'esci') {
      _quitting = true;
      await trayManager.destroy();
      await windowManager.setPreventClose(false);
      await windowManager.destroy();
      exit(0);
    }
  }
}
