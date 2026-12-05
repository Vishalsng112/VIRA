import 'dart:io';

void main() {
  final problems = <String>[];
  for (final root in ['lib', 'test']) {
    final directory = Directory(root);
    if (!directory.existsSync()) {
      continue;
    }
    for (final entity in directory.listSync(recursive: true)) {
      if (entity is! File || !entity.path.endsWith('.dart')) {
        continue;
      }
      if (entity.path.startsWith('lib/generated/')) {
        continue;
      }
      final lines = entity.readAsLinesSync();
      for (var index = 0; index < lines.length; index += 1) {
        final line = lines[index];
        final trimmed = line.trimLeft();
        if (trimmed.startsWith('// ignore:') ||
            trimmed.startsWith('// ignore_for_file:') ||
            trimmed.startsWith('#!')) {
          continue;
        }
        if (_hasComment(line)) {
          problems.add('${entity.path}:${index + 1}: ${line.trim()}');
        }
      }
    }
  }
  if (problems.isEmpty) {
    stdout.writeln('no comments found');
    return;
  }
  for (final problem in problems) {
    stdout.writeln(problem);
  }
  exitCode = 1;
}

bool _hasComment(String line) {
  var quote = '';
  var triple = false;
  var escaped = false;
  for (var index = 0; index < line.length; index += 1) {
    final char = line[index];
    if (quote.isNotEmpty) {
      if (escaped) {
        escaped = false;
        continue;
      }
      if (char == '\\') {
        escaped = true;
        continue;
      }
      if (triple) {
        if (line.startsWith(quote * 3, index)) {
          index += 2;
          quote = '';
          triple = false;
        }
      } else if (char == quote) {
        quote = '';
      }
      continue;
    }
    if (char == "'" || char == '"') {
      quote = char;
      triple = line.startsWith(char * 3, index);
      if (triple) {
        index += 2;
      }
      continue;
    }
    if (char == '/' && index + 1 < line.length) {
      final next = line[index + 1];
      if (next == '/' || next == '*') {
        return true;
      }
    }
  }
  return false;
}
