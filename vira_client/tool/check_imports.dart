import 'dart:io';

void main() {
  final problems = <String>[];
  final directory = Directory('lib');
  for (final entity in directory.listSync(recursive: true)) {
    if (entity is! File || !entity.path.endsWith('.dart')) {
      continue;
    }
    for (final line in entity.readAsLinesSync()) {
      final trimmed = line.trim();
      if (!trimmed.startsWith('import ')) {
        continue;
      }
      final match = RegExp(r"""import ['"]([^'"]+)['"]""").firstMatch(trimmed);
      if (match == null) {
        continue;
      }
      final target = match.group(1)!;
      final problem = _check(entity.path, target);
      if (problem != null) {
        problems.add('${entity.path}: $problem');
      }
    }
  }
  if (problems.isEmpty) {
    stdout.writeln('import boundaries ok');
    return;
  }
  for (final problem in problems) {
    stdout.writeln(problem);
  }
  exitCode = 1;
}

String? _check(String sourcePath, String target) {
  if (target.startsWith('dart:') || target.startsWith('package:')) {
    if (target.startsWith('package:vira_client/')) {
      final local = target.replaceFirst('package:vira_client/', 'lib/');
      return _checkLocal(sourcePath, local);
    }
    return null;
  }
  final sourceDirectory = File(sourcePath).parent.path;
  final resolved = _normalize('$sourceDirectory/$target');
  return _checkLocal(sourcePath, resolved);
}

String? _checkLocal(String sourcePath, String target) {
  final source = _layer(sourcePath);
  final destination = _layer(target);
  if (source == 'app' || source == 'bootstrap' || source == 'main') {
    return null;
  }
  if (destination == 'generated') {
    return null;
  }
  if (source == 'core' && destination != 'core') {
    return 'core must not import $destination';
  }
  if (source == 'features' &&
      (destination == 'app' || destination == 'bootstrap')) {
    return 'features must not import $destination';
  }
  final sourceFeature = _feature(sourcePath);
  final destinationFeature = _feature(target);
  if (sourceFeature != null &&
      destinationFeature != null &&
      sourceFeature != destinationFeature) {
    final allowed = 'lib/features/$destinationFeature/$destinationFeature.dart';
    if (target != allowed) {
      return 'features import other features only through $allowed';
    }
  }
  return null;
}

String _layer(String path) {
  final normalized = _normalize(path);
  if (normalized == 'lib/main.dart') {
    return 'main';
  }
  final parts = normalized.split('/');
  if (parts.length < 2) {
    return 'core';
  }
  return parts[1];
}

String? _feature(String path) {
  final normalized = _normalize(path);
  final parts = normalized.split('/');
  if (parts.length >= 3 && parts[0] == 'lib' && parts[1] == 'features') {
    return parts[2];
  }
  return null;
}

String _normalize(String path) {
  final parts = <String>[];
  for (final part in path.split('/')) {
    if (part.isEmpty || part == '.') {
      continue;
    }
    if (part == '..') {
      if (parts.isNotEmpty) {
        parts.removeLast();
      }
      continue;
    }
    parts.add(part);
  }
  return parts.join('/');
}
