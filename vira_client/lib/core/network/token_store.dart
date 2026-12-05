import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../config/app_config.dart';

class TokenStore {
  TokenStore(this._storage);

  final FlutterSecureStorage _storage;
  String? _token;

  String? get token => _token;

  Future<String?> restore() async {
    _token = await _storage.read(key: sessionStorageKey);
    return _token;
  }

  Future<void> save(String token) async {
    _token = token;
    await _storage.write(key: sessionStorageKey, value: token);
  }

  Future<void> clear() async {
    _token = null;
    await _storage.delete(key: sessionStorageKey);
  }
}
