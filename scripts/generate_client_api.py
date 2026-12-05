#!/usr/bin/env python3
"""Generate the Dart client surface from the frozen public OpenAPI document."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs" / "reference" / "openapi-app-v1.json"
OUTPUT = ROOT / "vira_client" / "lib" / "generated" / "api"

RESERVED = {
    "abstract", "as", "assert", "async", "await", "base", "break", "case",
    "catch", "class", "const", "continue", "covariant", "default", "deferred",
    "do", "dynamic", "else", "enum", "export", "extends", "external", "factory",
    "false", "final", "finally", "for", "get", "hide", "if", "implements",
    "import", "in", "interface", "is", "late", "library", "mixin", "new",
    "null", "on", "operator", "part", "required", "rethrow", "return", "sealed",
    "set", "show", "static", "super", "switch", "sync", "this", "throw", "true",
    "try", "typedef", "var", "void", "when", "while", "with", "yield",
}


def pascal(value: str) -> str:
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", value) if part]
    name = "".join(part[:1].upper() + part[1:] for part in parts) or "Model"
    if name[0].isdigit():
        name = f"T{name}"
    return name


def camel(value: str) -> str:
    name = pascal(value)
    name = name[:1].lower() + name[1:]
    return f"{name}Value" if name in RESERVED else name


def ref_name(value: str) -> str:
    return value.rsplit("/", 1)[-1]


class Generator:
    def __init__(self, schemas: dict) -> None:
        self.schemas = schemas
        self.names: dict[str, str] = {}
        used: set[str] = set()
        for raw in schemas:
            name = pascal(raw)
            candidate = name
            index = 2
            while candidate in used:
                candidate = f"{name}{index}"
                index += 1
            used.add(candidate)
            self.names[raw] = candidate

    def dart_name(self, raw: str) -> str:
        return self.names[raw]

    def type_of(self, schema: dict) -> str:
        if "$ref" in schema:
            return self.dart_name(ref_name(schema["$ref"]))
        for key in ("anyOf", "oneOf"):
            if key in schema:
                options = [item for item in schema[key] if item.get("type") != "null"]
                if len(options) == 1:
                    return self.type_of(options[0])
                return "dynamic"
        if "allOf" in schema:
            return "dynamic"
        kind = schema.get("type")
        if kind == "array":
            return f"List<{self.type_of(schema.get('items', {}))}>"
        if kind == "integer":
            return "int"
        if kind == "number":
            return "double"
        if kind == "boolean":
            return "bool"
        if kind == "string":
            return "String"
        if kind == "object":
            return "Map<String, dynamic>"
        return "dynamic"

    def is_enum_ref(self, schema: dict) -> bool:
        if "$ref" not in schema:
            return False
        target = self.schemas.get(ref_name(schema["$ref"]), {})
        return target.get("type") == "string" and "enum" in target

    def decode(self, expression: str, schema: dict, required: bool) -> str:
        if "$ref" in schema:
            name = self.dart_name(ref_name(schema["$ref"]))
            if self.is_enum_ref(schema):
                return f"{expression} as String" if required else f"{expression} as String?"
            if required:
                return f"{name}.fromJson({expression} as Map<String, dynamic>)"
            return (
                f"{expression} == null ? null : "
                f"{name}.fromJson({expression} as Map<String, dynamic>)"
            )
        for key in ("anyOf", "oneOf"):
            if key in schema:
                options = [item for item in schema[key] if item.get("type") != "null"]
                if len(options) == 1:
                    return self.decode(expression, options[0], required)
                return expression
        kind = schema.get("type")
        if kind == "array":
            inner = self.decode("item", schema.get("items", {}), True)
            opening = "(" + expression + " as List<dynamic>)"
            if not required:
                opening = "(" + expression + " as List<dynamic>?)"
            suffix = "?.map" if not required else ".map"
            return f"{opening}{suffix}((item) => {inner}).toList()"
        if kind == "integer":
            return f"({expression} as num).toInt()" if required else f"({expression} as num?)?.toInt()"
        if kind == "number":
            return f"({expression} as num).toDouble()" if required else f"({expression} as num?)?.toDouble()"
        if kind == "boolean":
            return f"{expression} as bool" if required else f"{expression} as bool?"
        if kind == "string":
            return f"{expression} as String" if required else f"{expression} as String?"
        if kind == "object":
            return (
                f"({expression} as Map).cast<String, dynamic>()"
                if required
                else f"({expression} as Map?)?.cast<String, dynamic>()"
            )
        return expression

    def encode(self, expression: str, schema: dict, required: bool) -> str:
        for key in ("anyOf", "oneOf"):
            if key in schema:
                options = [item for item in schema[key] if item.get("type") != "null"]
                if len(options) == 1:
                    return self.encode(expression, options[0], required)
                return expression
        if "$ref" in schema:
            if self.is_enum_ref(schema):
                return expression
            return expression + (".toJson()" if required else "?.toJson()")
        if schema.get("type") == "array":
            inner_schema = schema.get("items", {})
            if "$ref" in inner_schema and not self.is_enum_ref(inner_schema):
                suffix = ".map" if required else "?.map"
                return f"{expression}{suffix}((item) => item.toJson()).toList()"
            return expression
        return expression

    def field(self, key: str, schema: dict, required: bool) -> tuple[str, str]:
        name = camel(key)
        base = self.type_of(schema)
        dart_type = base if required or base == "dynamic" else f"{base}?"
        return name, dart_type

    def emit_object(self, raw: str, schema: dict) -> str:
        class_name = self.dart_name(raw)
        properties = schema.get("properties", {})
        required = set(schema.get("required", []))
        fields = []
        for key, definition in properties.items():
            name, dart_type = self.field(key, definition, key in required)
            if key in required:
                fields.append(f"    required this.{name},")
            else:
                fields.append(f"    this.{name},")
        body = [f"class {class_name} {{", f"  const {class_name}({{"]
        body.extend(fields)
        body.append("  });")
        body.append("")
        for key, definition in properties.items():
            name, dart_type = self.field(key, definition, key in required)
            body.append(f"  final {dart_type} {name};")
        body.append("")
        body.append(
            f"  factory {class_name}.fromJson(Map<String, dynamic> json) => {class_name}("
        )
        for key, definition in properties.items():
            name, _ = self.field(key, definition, key in required)
            value = self.decode(f"json['{key}']", definition, key in required)
            body.append(f"    {name}: {value},")
        body.append("  );")
        body.append("")
        body.append("  Map<String, dynamic> toJson() => {")
        for key, definition in properties.items():
            name, _ = self.field(key, definition, key in required)
            value = self.encode(name, definition, key in required)
            body.append(f"    '{key}': {value},")
        body.append("  };")
        body.append("}")
        return "\n".join(body)

    def emit(self) -> str:
        chunks = [
            "// Generated from docs/reference/openapi-app-v1.json. Do not edit.",
            "",
        ]
        for raw, schema in self.schemas.items():
            class_name = self.dart_name(raw)
            if schema.get("type") == "string" and "enum" in schema:
                chunks.append(f"typedef {class_name} = String;")
                chunks.append("")
                continue
            if schema.get("type") == "object" and schema.get("properties"):
                chunks.append(self.emit_object(raw, schema))
                chunks.append("")
                continue
            chunks.append(f"typedef {class_name} = {self.type_of(schema)};")
            chunks.append("")
        return "\n".join(chunks).rstrip() + "\n"


def build_paths(schema: dict) -> str:
    lines = [
        "// Generated from docs/reference/openapi-app-v1.json. Do not edit.",
        "",
        "abstract final class ApiPaths {",
    ]
    for index, path in enumerate(sorted(schema["paths"])):
        name = camel(path.replace("/", " ").replace("{", " ").replace("}", " "))
        lines.append(f"  static const String {name} = '{path}';")
    lines.append("")
    lines.append("  static String resolve(String template, Map<String, String> values) {")
    lines.append("    var path = template;")
    lines.append("    for (final entry in values.entries) {")
    lines.append("      path = path.replaceAll('{${entry.key}}', entry.value);")
    lines.append("    }")
    lines.append("    return path;")
    lines.append("  }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def build_client(schema: dict) -> str:
    return '''// Generated from docs/reference/openapi-app-v1.json. Do not edit.

import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

class ApiException implements Exception {
  ApiException(this.statusCode, this.code, this.message, {this.correlationId});

  final int statusCode;
  final String code;
  final String message;
  final String? correlationId;

  bool get isAuthFailure => statusCode == 401;
  bool get isForbidden => statusCode == 403;

  @override
  String toString() => message;
}

class ServerSentEvent {
  const ServerSentEvent({
    required this.id,
    required this.event,
    required this.data,
  });

  final String? id;
  final String event;
  final Map<String, dynamic> data;
}

class GeneratedApiClient {
  GeneratedApiClient({
    required this.baseUrl,
    required this.tokenProvider,
    http.Client? transport,
    this.timeout = const Duration(seconds: 30),
  }) : _transport = transport ?? http.Client();

  final String baseUrl;
  final String? Function() tokenProvider;
  final Duration timeout;
  final http.Client _transport;

  Uri _uri(String path, Map<String, String?>? query) {
    final uri = Uri.parse('$baseUrl$path');
    if (query == null || query.isEmpty) {
      return uri;
    }
    return uri.replace(
      queryParameters: {
        for (final entry in query.entries)
          if (entry.value != null) entry.key: entry.value!,
      },
    );
  }

  Map<String, String> _headers({bool json = true}) {
    final token = tokenProvider();
    return {
      if (json) 'content-type': 'application/json',
      'accept': 'application/json',
      if (token != null && token.isNotEmpty) 'authorization': 'Bearer $token',
    };
  }

  Future<T> get<T>(
    String path, {
    Map<String, String?>? query,
    required T Function(Object? value) decode,
  }) {
    return _send('GET', path, query: query, decode: decode);
  }

  Future<T> post<T>(
    String path, {
    Object? body,
    Map<String, String?>? query,
    required T Function(Object? value) decode,
  }) {
    return _send('POST', path, body: body, query: query, decode: decode);
  }

  Future<T> put<T>(
    String path, {
    Object? body,
    Map<String, String?>? query,
    required T Function(Object? value) decode,
  }) {
    return _send('PUT', path, body: body, query: query, decode: decode);
  }

  Future<T> patch<T>(
    String path, {
    Object? body,
    Map<String, String?>? query,
    required T Function(Object? value) decode,
  }) {
    return _send('PATCH', path, body: body, query: query, decode: decode);
  }

  Future<void> delete(String path, {Map<String, String?>? query}) async {
    final response = await _transport
        .delete(_uri(path, query), headers: _headers(json: false))
        .timeout(timeout);
    _check(response);
  }

  Future<T> upload<T>(
    String path, {
    required List<int> bytes,
    required String filename,
    Map<String, String?>? query,
    required T Function(Object? value) decode,
  }) async {
    final request = http.MultipartRequest('POST', _uri(path, query));
    request.headers.addAll(_headers(json: false));
    request.files.add(http.MultipartFile.fromBytes(
      'file',
      bytes,
      filename: filename,
    ));
    final streamed = await _transport.send(request).timeout(timeout);
    final response = await http.Response.fromStream(streamed);
    _check(response);
    return decode(jsonDecode(response.body));
  }

  Future<T> _send<T>(
    String method,
    String path, {
    Object? body,
    Map<String, String?>? query,
    required T Function(Object? value) decode,
  }) async {
    final request = http.Request(method, _uri(path, query));
    request.headers.addAll(_headers(json: body != null));
    if (body != null) {
      request.body = jsonEncode(body);
    }
    final streamed = await _transport.send(request).timeout(timeout);
    final response = await http.Response.fromStream(streamed);
    _check(response);
    if (response.body.isEmpty) {
      return decode(null);
    }
    return decode(jsonDecode(response.body));
  }

  Stream<ServerSentEvent> stream(
    String path, {
    Map<String, String?>? query,
    String? lastEventId,
  }) async* {
    final request = http.Request('GET', _uri(path, query));
    request.headers.addAll(_headers(json: false));
    request.headers['accept'] = 'text/event-stream';
    if (lastEventId != null) {
      request.headers['last-event-id'] = lastEventId;
    }
    final response = await _transport.send(request).timeout(timeout);
    if (response.statusCode < 200 || response.statusCode >= 300) {
      final text = await response.stream.bytesToString();
      throw ApiException(response.statusCode, 'stream.error', text);
    }
    var event = 'message';
    String? id;
    final data = <String>[];
    await for (final line in response.stream
        .transform(utf8.decoder)
        .transform(const LineSplitter())) {
      if (line.isEmpty) {
        if (data.isNotEmpty) {
          yield ServerSentEvent(
            id: id,
            event: event,
            data: (jsonDecode(data.join('\\n')) as Map).cast<String, dynamic>(),
          );
        }
        event = 'message';
        id = null;
        data.clear();
        continue;
      }
      if (line.startsWith(':')) {
        continue;
      }
      final separator = line.indexOf(':');
      final field = separator < 0 ? line : line.substring(0, separator);
      final value = separator < 0 ? '' : line.substring(separator + 1).trimLeft();
      switch (field) {
        case 'id':
          id = value;
        case 'event':
          event = value;
        case 'data':
          data.add(value);
      }
    }
  }

  void _check(http.Response response) {
    if (response.statusCode >= 200 && response.statusCode < 300) {
      return;
    }
    var code = 'request.failed';
    var message = response.reasonPhrase ?? 'request failed';
    String? correlationId;
    try {
      final payload = jsonDecode(response.body);
      if (payload is Map && payload['error'] is Map) {
        final error = payload['error'] as Map;
        code = (error['code'] ?? code).toString();
        message = (error['message'] ?? message).toString();
        correlationId = error['correlation_id']?.toString();
      }
    } catch (_) {
      code = 'request.failed';
    }
    throw ApiException(
      response.statusCode,
      code,
      message,
      correlationId: correlationId,
    );
  }
}
'''


def main() -> int:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    generator = Generator(schema["components"]["schemas"])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "models.dart").write_text(generator.emit(), encoding="utf-8")
    (OUTPUT / "paths.dart").write_text(build_paths(schema), encoding="utf-8")
    (OUTPUT / "client.dart").write_text(build_client(schema), encoding="utf-8")
    (OUTPUT / "api.dart").write_text(
        "// Generated. Do not edit.\n\n"
        "export 'client.dart';\n"
        "export 'models.dart';\n"
        "export 'paths.dart';\n",
        encoding="utf-8",
    )
    print(f"Generated {len(schema['components']['schemas'])} models and "
          f"{len(schema['paths'])} paths in {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
