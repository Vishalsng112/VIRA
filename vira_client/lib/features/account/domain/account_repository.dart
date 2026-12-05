import '../../../generated/api/api.dart';

abstract interface class AccountRepository {
  Future<AccountSummary> account();
  Future<void> changePassword(String current, String next);
  Future<void> revokeAllSessions();
  Future<Map<String, dynamic>> export();
  Future<void> deleteAccount();
}
