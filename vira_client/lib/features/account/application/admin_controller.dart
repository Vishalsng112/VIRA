import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/providers.dart';
import '../../../generated/api/api.dart';
import '../data/account_repository_impl.dart';
import '../data/admin_repository_impl.dart';
import '../domain/account_repository.dart';
import '../domain/admin_repository.dart';

final accountRepositoryProvider = Provider<AccountRepository>(
  (ref) => AccountRepositoryImpl(ref.watch(apiClientProvider)),
);

final adminRepositoryProvider = Provider<AdminRepository>(
  (ref) => AdminRepositoryImpl(ref.watch(apiClientProvider)),
);

class AdminState {
  const AdminState({
    this.users = const [],
    this.organizations = const [],
    this.audit = const [],
    this.jobs = const [],
    this.operationsHealth = const {},
    this.knowledgeHealth = const {},
    this.evaluations = const [],
  });

  final List<User> users;
  final List<Organization> organizations;
  final List<AuditEntry> audit;
  final List<Job> jobs;
  final Map<String, dynamic> operationsHealth;
  final Map<String, dynamic> knowledgeHealth;
  final List<Map<String, dynamic>> evaluations;
}

final adminProvider =
    AsyncNotifierProvider.autoDispose<AdminController, AdminState>(
      AdminController.new,
    );

class AdminController extends AutoDisposeAsyncNotifier<AdminState> {
  @override
  Future<AdminState> build() {
    return _load(ref.watch(adminRepositoryProvider));
  }

  Future<AdminState> _load(AdminRepository repository) async {
    final users = await repository.users();
    final organizations = await repository.organizations();
    final audit = await repository.audit();
    final jobs = await repository.jobs();
    final operations = await repository.operationsHealth();
    final knowledge = await repository.knowledgeHealth();
    final evaluations = await repository.knowledgeEvaluations();
    return AdminState(
      users: users.items,
      organizations: organizations.items,
      audit: audit.items,
      jobs: jobs.items,
      operationsHealth: operations,
      knowledgeHealth: knowledge,
      evaluations: evaluations,
    );
  }

  Future<void> refresh() async {
    state = const AsyncLoading();
    state = await AsyncValue.guard(
      () => _load(ref.read(adminRepositoryProvider)),
    );
  }

  Future<User?> createUser({
    required String username,
    required String password,
    String role = 'user',
  }) async {
    try {
      final user = await ref
          .read(adminRepositoryProvider)
          .createUser(username: username, password: password, role: role);
      final current = state.valueOrNull;
      if (current != null) {
        state = AsyncData(
          AdminState(
            users: [...current.users, user],
            organizations: current.organizations,
            audit: current.audit,
            jobs: current.jobs,
            operationsHealth: current.operationsHealth,
            knowledgeHealth: current.knowledgeHealth,
            evaluations: current.evaluations,
          ),
        );
      }
      return user;
    } catch (_) {
      return null;
    }
  }

  Future<void> setUserStatus(User user, String status) async {
    final updated = await ref
        .read(adminRepositoryProvider)
        .updateUser(user.publicId, status: status);
    final current = state.valueOrNull;
    if (current != null) {
      state = AsyncData(
        AdminState(
          users: [
            for (final item in current.users)
              if (item.publicId == user.publicId) updated else item,
          ],
          organizations: current.organizations,
          audit: current.audit,
          jobs: current.jobs,
          operationsHealth: current.operationsHealth,
          knowledgeHealth: current.knowledgeHealth,
          evaluations: current.evaluations,
        ),
      );
    }
  }

  Future<void> reindex() async {
    await ref.read(adminRepositoryProvider).reindex();
    await refresh();
  }
}
