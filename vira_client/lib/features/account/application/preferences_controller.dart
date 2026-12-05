import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/network/preferences.dart';

class PreferencesState {
  const PreferencesState({
    this.notificationsEnabled = true,
    this.agentResults = true,
    this.approvals = true,
    this.deviceAlerts = true,
    this.knowledgeUpdates = false,
    this.diagnosticsEnabled = false,
  });

  final bool notificationsEnabled;
  final bool agentResults;
  final bool approvals;
  final bool deviceAlerts;
  final bool knowledgeUpdates;
  final bool diagnosticsEnabled;

  PreferencesState copyWith({
    bool? notificationsEnabled,
    bool? agentResults,
    bool? approvals,
    bool? deviceAlerts,
    bool? knowledgeUpdates,
    bool? diagnosticsEnabled,
  }) {
    return PreferencesState(
      notificationsEnabled: notificationsEnabled ?? this.notificationsEnabled,
      agentResults: agentResults ?? this.agentResults,
      approvals: approvals ?? this.approvals,
      deviceAlerts: deviceAlerts ?? this.deviceAlerts,
      knowledgeUpdates: knowledgeUpdates ?? this.knowledgeUpdates,
      diagnosticsEnabled: diagnosticsEnabled ?? this.diagnosticsEnabled,
    );
  }
}

final preferencesProvider =
    NotifierProvider<PreferencesController, PreferencesState>(
      PreferencesController.new,
    );

class PreferencesController extends Notifier<PreferencesState> {
  static const _notificationsKey = 'vira.prefs.notifications';
  static const _agentResultsKey = 'vira.prefs.agent_results';
  static const _approvalsKey = 'vira.prefs.approvals';
  static const _deviceAlertsKey = 'vira.prefs.device_alerts';
  static const _knowledgeUpdatesKey = 'vira.prefs.knowledge_updates';
  static const _diagnosticsKey = 'vira.prefs.diagnostics';

  SharedPreferences? _preferences;

  @override
  PreferencesState build() {
    unawaited(Future.microtask(_load));
    return const PreferencesState();
  }

  Future<void> _load() async {
    final preferences = await ref.read(sharedPreferencesProvider.future);
    _preferences = preferences;
    state = PreferencesState(
      notificationsEnabled: preferences.getBool(_notificationsKey) ?? true,
      agentResults: preferences.getBool(_agentResultsKey) ?? true,
      approvals: preferences.getBool(_approvalsKey) ?? true,
      deviceAlerts: preferences.getBool(_deviceAlertsKey) ?? true,
      knowledgeUpdates: preferences.getBool(_knowledgeUpdatesKey) ?? false,
      diagnosticsEnabled: preferences.getBool(_diagnosticsKey) ?? false,
    );
  }

  Future<void> setNotifications(bool value) async {
    state = state.copyWith(notificationsEnabled: value);
    await _preferences?.setBool(_notificationsKey, value);
  }

  Future<void> setAgentResults(bool value) async {
    state = state.copyWith(agentResults: value);
    await _preferences?.setBool(_agentResultsKey, value);
  }

  Future<void> setApprovals(bool value) async {
    state = state.copyWith(approvals: value);
    await _preferences?.setBool(_approvalsKey, value);
  }

  Future<void> setDeviceAlerts(bool value) async {
    state = state.copyWith(deviceAlerts: value);
    await _preferences?.setBool(_deviceAlertsKey, value);
  }

  Future<void> setKnowledgeUpdates(bool value) async {
    state = state.copyWith(knowledgeUpdates: value);
    await _preferences?.setBool(_knowledgeUpdatesKey, value);
  }

  Future<void> setDiagnostics(bool value) async {
    state = state.copyWith(diagnosticsEnabled: value);
    await _preferences?.setBool(_diagnosticsKey, value);
  }

  Future<void> clearCache() async {
    final preferences = _preferences;
    if (preferences == null) {
      return;
    }
    for (final key in preferences.getKeys().toList()) {
      if (key.startsWith('vira.draft.')) {
        await preferences.remove(key);
      }
    }
  }
}
