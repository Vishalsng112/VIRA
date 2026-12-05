import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../generated/api/api.dart';
import 'admin_controller.dart';

class AccountState {
  const AccountState({this.account, this.loading = false, this.error});

  final AccountSummary? account;
  final bool loading;
  final String? error;

  AccountState copyWith({
    AccountSummary? account,
    bool? loading,
    String? error,
    bool clearError = false,
  }) {
    return AccountState(
      account: account ?? this.account,
      loading: loading ?? this.loading,
      error: clearError ? null : (error ?? this.error),
    );
  }
}

final accountProvider =
    NotifierProvider.autoDispose<AccountController, AccountState>(
      AccountController.new,
    );

class AccountController extends AutoDisposeNotifier<AccountState> {
  @override
  AccountState build() {
    unawaited(Future.microtask(load));
    return const AccountState(loading: true);
  }

  Future<void> load() async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      final account = await ref.read(accountRepositoryProvider).account();
      state = state.copyWith(account: account, loading: false);
    } catch (error) {
      state = state.copyWith(loading: false, error: error.toString());
    }
  }

  Future<bool> changePassword(String current, String next) async {
    try {
      await ref.read(accountRepositoryProvider).changePassword(current, next);
      return true;
    } catch (error) {
      state = state.copyWith(error: error.toString());
      return false;
    }
  }

  Future<void> revokeSessions() async {
    await ref.read(accountRepositoryProvider).revokeAllSessions();
  }

  Future<Map<String, dynamic>?> export() async {
    try {
      return await ref.read(accountRepositoryProvider).export();
    } catch (error) {
      state = state.copyWith(error: error.toString());
      return null;
    }
  }

  Future<bool> deleteAccount() async {
    try {
      await ref.read(accountRepositoryProvider).deleteAccount();
      return true;
    } catch (error) {
      state = state.copyWith(error: error.toString());
      return false;
    }
  }
}
