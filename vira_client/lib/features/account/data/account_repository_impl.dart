import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/account_repository.dart';

class AccountRepositoryImpl implements AccountRepository {
  AccountRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<AccountSummary> account() => _api.account();

  @override
  Future<void> changePassword(String current, String next) {
    return _api.changePassword(current, next);
  }

  @override
  Future<void> revokeAllSessions() => _api.revokeAllSessions();

  @override
  Future<Map<String, dynamic>> export() => _api.exportAccount();

  @override
  Future<void> deleteAccount() => _api.deleteAccount();
}
