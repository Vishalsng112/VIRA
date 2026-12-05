import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/config/app_config.dart';
import '../../../core/network/preferences.dart';
import '../../../core/network/providers.dart';
import '../data/session_repository.dart';
import '../domain/session_state.dart';

final sessionRepositoryProvider = Provider<SessionRepository>(
  (ref) => SessionRepository(
    ref.watch(apiClientProvider),
    ref.watch(tokenStoreProvider),
  ),
);

final sessionProvider = NotifierProvider<SessionController, SessionState>(
  SessionController.new,
);

class SessionController extends Notifier<SessionState> {
  @override
  SessionState build() {
    ref.read(authEventsProvider).onUnauthorized = _lock;
    unawaited(_restore());
    return const SessionState(loading: true);
  }

  void _lock() {
    if (!state.isAuthenticated && !state.loading) {
      return;
    }
    unawaited(_clearSession());
  }

  Future<void> _clearSession() async {
    state = const SessionState();
    await ref.read(sessionRepositoryProvider).clearToken();
  }

  Future<void> _restore() async {
    final preferences = await ref.read(sharedPreferencesProvider.future);
    final savedEndpoint = preferences.getString(endpointStorageKey);
    if (savedEndpoint != null && savedEndpoint.isNotEmpty) {
      await ref.read(endpointProvider.notifier).update(savedEndpoint);
    }
    final repository = ref.read(sessionRepositoryProvider);
    final token = await repository.restoreToken();
    if (token == null) {
      state = const SessionState();
      return;
    }
    try {
      final user = await repository.me();
      state = SessionState(token: token, user: user);
    } catch (_) {
      await repository.clearToken();
      state = const SessionState();
    }
  }

  Future<void> login(String username, String password) async {
    state = const SessionState(loading: true);
    final repository = ref.read(sessionRepositoryProvider);
    try {
      final token = await repository.login(username, password);
      final user = await repository.me();
      state = SessionState(token: token, user: user);
    } catch (error) {
      state = SessionState(error: error.toString());
    }
  }

  Future<void> logout() async {
    final repository = ref.read(sessionRepositoryProvider);
    state = const SessionState(loading: true);
    await repository.logout();
    state = const SessionState();
  }

  void clearError() {
    if (state.error != null) {
      state = state.copyWith(clearError: true);
    }
  }
}
