// Generated from docs/reference/openapi-app-v1.json. Do not edit.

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
    request.files.add(
      http.MultipartFile.fromBytes('file', bytes, filename: filename),
    );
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
    await for (final line
        in response.stream
            .transform(utf8.decoder)
            .transform(const LineSplitter())) {
      if (line.isEmpty) {
        if (data.isNotEmpty) {
          yield ServerSentEvent(
            id: id,
            event: event,
            data: (jsonDecode(data.join('\n')) as Map).cast<String, dynamic>(),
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
      final value = separator < 0
          ? ''
          : line.substring(separator + 1).trimLeft();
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
