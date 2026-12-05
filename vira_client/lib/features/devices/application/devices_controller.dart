import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/providers.dart';
import '../../../generated/api/api.dart';
import '../data/device_credential_store.dart';
import '../data/device_repository_impl.dart';
import '../domain/device_repository.dart';

final deviceRepositoryProvider = Provider<DeviceRepository>(
  (ref) => DeviceRepositoryImpl(ref.watch(apiClientProvider)),
);

final deviceCredentialStoreProvider = Provider<DeviceCredentialStore>(
  (ref) => DeviceCredentialStore(ref.watch(secureStorageProvider)),
);

class DevicesState {
  const DevicesState({
    this.devices = const [],
    this.selected,
    this.consents = const {},
    this.insights = const [],
    this.trend = const [],
    this.pairing,
    this.credential,
    this.loading = false,
    this.error,
  });

  final List<Device> devices;
  final Device? selected;
  final Map<String, bool> consents;
  final List<InsightSummary> insights;
  final List<TrendPoint> trend;
  final PairingSession? pairing;
  final DeviceCredential? credential;
  final bool loading;
  final String? error;

  DevicesState copyWith({
    List<Device>? devices,
    Device? selected,
    Map<String, bool>? consents,
    List<InsightSummary>? insights,
    List<TrendPoint>? trend,
    PairingSession? pairing,
    DeviceCredential? credential,
    bool? loading,
    String? error,
    bool clearSelected = false,
    bool clearPairing = false,
    bool clearError = false,
  }) {
    return DevicesState(
      devices: devices ?? this.devices,
      selected: clearSelected ? null : (selected ?? this.selected),
      consents: consents ?? this.consents,
      insights: insights ?? this.insights,
      trend: trend ?? this.trend,
      pairing: clearPairing ? null : (pairing ?? this.pairing),
      credential: credential ?? this.credential,
      loading: loading ?? this.loading,
      error: clearError ? null : (error ?? this.error),
    );
  }
}

final devicesProvider =
    NotifierProvider.autoDispose<DevicesController, DevicesState>(
      DevicesController.new,
    );

class DevicesController extends AutoDisposeNotifier<DevicesState> {
  @override
  DevicesState build() {
    unawaited(Future.microtask(load));
    return const DevicesState(loading: true);
  }

  DeviceRepository get _repository => ref.read(deviceRepositoryProvider);

  Future<void> load() async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      final page = await _repository.devices();
      final credential = await ref.read(deviceCredentialStoreProvider).read();
      state = state.copyWith(
        devices: page.items,
        credential: credential,
        loading: false,
      );
    } catch (error) {
      state = state.copyWith(loading: false, error: error.toString());
    }
  }

  Future<void> select(String deviceId) async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      final device = await _repository.get(deviceId);
      final consent = await _repository.consent(deviceId);
      final insights = await _repository.insights(deviceId);
      final trend = await _repository.trend(deviceId);
      state = state.copyWith(
        selected: device,
        consents: {
          for (final item in consent.items) item.eventType: item.granted,
        },
        insights: insights.items,
        trend: trend.items,
        loading: false,
      );
    } catch (error) {
      state = state.copyWith(loading: false, error: error.toString());
    }
  }

  Future<void> setConsent(String eventType, bool granted) async {
    final device = state.selected;
    if (device == null) {
      return;
    }
    try {
      final consent = await _repository.setConsent(
        device.deviceId,
        eventType: eventType,
        granted: granted,
      );
      state = state.copyWith(
        consents: {...state.consents, consent.eventType: consent.granted},
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> revoke(String deviceId) async {
    try {
      await _repository.revoke(deviceId);
      state = state.copyWith(
        devices: state.devices
            .where((device) => device.deviceId != deviceId)
            .toList(),
        clearSelected: true,
        clearError: true,
      );
      final credential = state.credential;
      if (credential?.deviceId == deviceId) {
        await ref.read(deviceCredentialStoreProvider).clear();
        state = state.copyWith(credential: null);
      }
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<PairingSession?> createPairing({String deviceName = ''}) async {
    try {
      final pairing = await _repository.createPairing(deviceName: deviceName);
      state = state.copyWith(pairing: pairing, clearError: true);
      return pairing;
    } catch (error) {
      state = state.copyWith(error: error.toString());
      return null;
    }
  }

  Future<void> refreshPairing() async {
    final pairing = state.pairing;
    if (pairing == null) {
      return;
    }
    try {
      final updated = await _repository.pairing(pairing.pairingId);
      state = state.copyWith(pairing: updated, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> cancelPairing() async {
    final pairing = state.pairing;
    if (pairing == null) {
      return;
    }
    try {
      await _repository.cancelPairing(pairing.pairingId);
    } finally {
      state = state.copyWith(clearPairing: true);
    }
  }

  Future<bool> claim({
    required String code,
    required String name,
    required String platform,
  }) async {
    try {
      final registration = await _repository.claim(
        code: code,
        name: name,
        platform: platform,
        appVersion: '0.8.0-alpha.1',
        capabilities: const ['device_status', 'consent'],
      );
      await ref.read(deviceCredentialStoreProvider).save(registration);
      state = state.copyWith(
        credential: DeviceCredential(
          deviceId: registration.device.deviceId,
          credential: registration.credential,
          name: registration.device.name,
        ),
        clearError: true,
      );
      await load();
      return true;
    } catch (error) {
      state = state.copyWith(error: error.toString());
      return false;
    }
  }

  void clearSelection() {
    state = state.copyWith(clearSelected: true);
  }
}
