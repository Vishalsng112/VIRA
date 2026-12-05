import '../../../generated/api/api.dart';

abstract interface class AdminRepository {
  Future<PageUser> users({String? cursor});
  Future<User> createUser({
    required String username,
    required String password,
    String role = 'user',
  });
  Future<User> updateUser(String publicId, {String? role, String? status});
  Future<void> deleteUser(String publicId);
  Future<PageOrganization> organizations({String? cursor});
  Future<PageAuditEntry> audit({String? cursor});
  Future<Map<String, dynamic>> operationsHealth();
  Future<PageJob> jobs({String? cursor});
  Future<Map<String, dynamic>> knowledgeHealth();
  Future<List<Map<String, dynamic>>> knowledgeEvaluations();
  Future<Map<String, dynamic>> reindex();
}
