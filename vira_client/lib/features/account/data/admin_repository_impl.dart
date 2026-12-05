import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/admin_repository.dart';

class AdminRepositoryImpl implements AdminRepository {
  AdminRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<PageUser> users({String? cursor}) => _api.adminUsers(cursor: cursor);

  @override
  Future<User> createUser({
    required String username,
    required String password,
    String role = 'user',
  }) {
    return _api.adminCreateUser(
      username: username,
      password: password,
      role: role,
    );
  }

  @override
  Future<User> updateUser(String publicId, {String? role, String? status}) {
    return _api.adminUpdateUser(publicId, role: role, status: status);
  }

  @override
  Future<void> deleteUser(String publicId) {
    return _api.adminDeleteUser(publicId);
  }

  @override
  Future<PageOrganization> organizations({String? cursor}) {
    return _api.adminOrganizations(cursor: cursor);
  }

  @override
  Future<PageAuditEntry> audit({String? cursor}) {
    return _api.adminAudit(cursor: cursor);
  }

  @override
  Future<Map<String, dynamic>> operationsHealth() {
    return _api.adminOperationsHealth();
  }

  @override
  Future<PageJob> jobs({String? cursor}) => _api.adminJobs(cursor: cursor);

  @override
  Future<Map<String, dynamic>> knowledgeHealth() {
    return _api.adminKnowledgeHealth();
  }

  @override
  Future<List<Map<String, dynamic>>> knowledgeEvaluations() {
    return _api.adminKnowledgeEvaluations();
  }

  @override
  Future<Map<String, dynamic>> reindex() {
    return _api.adminKnowledgeReindex();
  }
}
