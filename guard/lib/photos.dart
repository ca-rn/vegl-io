// Foto dal posto: si copiano nella cartella dell'app prima di metterle in coda (la fotocamera le
// lascia in una cartella temporanea che Android può svuotare), si cancellano dopo l'invio.
import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:sqflite/sqflite.dart';

import 'core/queue.dart';

Future<Directory> _dir() async {
  final d = Directory(p.join(await getDatabasesPath(), 'foto'));
  if (!await d.exists()) await d.create(recursive: true);
  return d;
}

/// Copia la foto scattata nella cartella dell'app e restituisce il nuovo percorso.
Future<String> keepPhoto(String path) async {
  final ext = p.extension(path).toLowerCase() == '.png' ? '.png' : '.jpg';
  final dest = p.join((await _dir()).path, '${newClientId()}$ext');
  await File(path).copy(dest);
  try {
    await File(path).delete();
  } catch (_) {
    // la copia temporanea resta: la cancellerà Android
  }
  return dest;
}

Future<List<int>?> readPhoto(String path) async {
  final f = File(path);
  return await f.exists() ? f.readAsBytes() : null;
}

Future<void> deletePhoto(String path) async {
  final f = File(path);
  if (await f.exists()) await f.delete();
}
