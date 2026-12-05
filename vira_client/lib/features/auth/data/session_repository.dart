import '../../../core/network/api_client.dart';
import '../../../core/network/token_store.dart';
import '../../../generated/api/api.dart';

class SessionRepository {
  SessionRepository(this._api, this._tokens);

  final ApiClient _api;
  final TokenStore _tokens;

  Future<String?> restoreToken() => _tokens.restore();

  Future<void> saveToken(String token) => _tokens.save(token);

  Future<void> clearToken() => _tokens.clear();

  Future<String> login(String username, String password) async {
    final response = await _api.login(username, password);
    await _tokens.save(response.accessToken);
    return response.accessToken;
  }

  Future<AppUser> me() => _api.me();

  Future<void> logout() async {
    try {
      await _api.logout();
    } finally {
      await _tokens.clear();
    }
  }
}
