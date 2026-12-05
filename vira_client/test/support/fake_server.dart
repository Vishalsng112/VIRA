import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:vira_client/generated/api/api.dart';

Map<String, dynamic> userJson({
  String username = 'admin',
  List<String> roles = const ['admin'],
}) {
  return {
    'user_id': 1,
    'public_id': 'public',
    'username': username,
    'roles': roles,
    'organization_ids': <String>[],
  };
}

Map<String, dynamic> loginJson({String token = 'token'}) {
  return {
    'access_token': token,
    'token_type': 'bearer',
    'expires_at': '2099-01-01T00:00:00+00:00',
    'user': userJson(),
  };
}

Map<String, dynamic> bootstrapJson({
  bool chat = true,
  bool devEnvironment = true,
  bool knowledge = true,
  bool devices = true,
  bool admin = true,
}) {
  return {
    'server': {'version': 'test', 'protocol': 'app-v1', 'environment': 'test'},
    'user': userJson(),
    'organization': null,
    'agents': <Object>[],
    'workspaces': <Object>[],
    'models': {'default_model': 'echo', 'models': <Object>[]},
    'capabilities': {
      'chat': chat,
      'dev_environment': devEnvironment,
      'knowledge': knowledge,
      'devices': devices,
      'admin': admin,
      'notifications': true,
      'uploads': true,
      'approvals': true,
    },
  };
}

http.Response jsonResponse(Object body, {int status = 200}) {
  return http.Response(
    jsonEncode(body),
    status,
    headers: {'content-type': 'application/json'},
  );
}

GeneratedApiClient generatedClient(
  MockClient transport, {
  String? token,
  String baseUrl = 'http://test',
}) {
  return GeneratedApiClient(
    baseUrl: baseUrl,
    tokenProvider: () => token,
    transport: transport,
  );
}
