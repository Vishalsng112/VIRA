import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../config/app_config.dart';
import 'endpoint_store.dart';
import 'health_probe.dart';
import 'preferences.dart';

class EndpointState {
  const EndpointState({
    required this.baseUrl,
    this.checking = false,
    this.healthy = false,
    this.error,
  });

  final String baseUrl;
  final bool checking;
  final bool healthy;
  final String? error;

  EndpointState copyWith({
    String? baseUrl,
    bool? checking,
    bool? healthy,
    String? error,
    bool clearError = false,
  }) {
    return EndpointState(
      baseUrl: baseUrl ?? this.baseUrl,
      checking: checking ?? this.checking,
      healthy: healthy ?? this.healthy,
      error: clearError ? null : (error ?? this.error),
    );
  }
}

class EndpointController extends Notifier<EndpointState> {
  @override
  EndpointState build() {
    unawaited(_restore());
    return const EndpointState(baseUrl: defaultServerUrl);
  }

  Future<void> _restore() async {
    final preferences = await ref.read(sharedPreferencesProvider.future);
    final saved = preferences.getString(endpointStorageKey);
    if (saved != null && saved.isNotEmpty && saved != state.baseUrl) {
      state = state.copyWith(baseUrl: saved, clearError: true);
    }
  }

  Future<void> update(String baseUrl) async {
    final value = normalizeBaseUrl(baseUrl);
    state = state.copyWith(baseUrl: value, clearError: true);
    final preferences = await ref.read(sharedPreferencesProvider.future);
    await EndpointStore(preferences).write(value);
  }

  Future<bool> check() async {
    state = state.copyWith(checking: true, clearError: true);
    try {
      final healthy = await ref.read(healthProbeProvider).check(state.baseUrl);
      state = state.copyWith(checking: false, healthy: healthy);
      if (!healthy) {
        state = state.copyWith(error: 'server did not report ok');
      }
      return healthy;
    } catch (error) {
      state = state.copyWith(
        checking: false,
        healthy: false,
        error: error.toString(),
      );
      return false;
    }
  }

  Future<bool> updateAndCheck(String baseUrl) async {
    await update(baseUrl);
    return check();
  }
}
