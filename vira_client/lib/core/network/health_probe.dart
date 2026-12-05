import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;

class HealthProbe {
  HealthProbe({http.Client? client}) : _client = client ?? http.Client();

  final http.Client _client;

  Future<bool> check(String baseUrl) async {
    final response = await _client
        .get(Uri.parse('$baseUrl/livez'))
        .timeout(const Duration(seconds: 5));
    final payload = jsonDecode(response.body);
    return response.statusCode == 200 &&
        payload is Map &&
        payload['status'] == 'ok';
  }
}

final healthProbeProvider = Provider<HealthProbe>((ref) => HealthProbe());
