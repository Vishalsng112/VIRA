import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/device_repository.dart';

class DeviceRepositoryImpl implements DeviceRepository {
  DeviceRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<PageDevice> devices({String? cursor}) => _api.devices(cursor: cursor);

  @override
  Future<Device> get(String deviceId) => _api.device(deviceId);

  @override
  Future<Device> update(String deviceId, {String? name, String? visibility}) {
    return _api.updateDevice(deviceId, name: name, visibility: visibility);
  }

  @override
  Future<void> revoke(String deviceId) => _api.revokeDevice(deviceId);

  @override
  Future<PageInsightSummary> insights(String deviceId, {int days = 30}) {
    return _api.deviceInsights(deviceId, days: days);
  }

  @override
  Future<PageTrendPoint> trend(String deviceId, {int days = 30}) {
    return _api.deviceTrend(deviceId, days: days);
  }

  @override
  Future<PageConsent> consent(String deviceId) => _api.deviceConsent(deviceId);

  @override
  Future<Consent> setConsent(
    String deviceId, {
    required String eventType,
    required bool granted,
  }) {
    return _api.setDeviceConsent(
      deviceId,
      eventType: eventType,
      granted: granted,
    );
  }

  @override
  Future<PageDeviceCommand> commands(String deviceId) {
    return _api.deviceCommands(deviceId);
  }

  @override
  Future<DeviceCommand> createCommand(
    String deviceId, {
    required String commandType,
    Map<String, dynamic> payload = const {},
  }) {
    return _api.createDeviceCommand(
      deviceId,
      commandType: commandType,
      payload: payload,
    );
  }

  @override
  Future<PairingSession> createPairing({
    String deviceName = '',
    int ttlSeconds = 600,
  }) {
    return _api.createPairing(deviceName: deviceName, ttlSeconds: ttlSeconds);
  }

  @override
  Future<PairingSession> pairing(String pairingId) => _api.pairing(pairingId);

  @override
  Future<void> cancelPairing(String pairingId) {
    return _api.cancelPairing(pairingId);
  }

  @override
  Future<DeviceRegistration> claim({
    required String code,
    required String name,
    required String platform,
    String appVersion = '',
    List<String> capabilities = const [],
  }) {
    return _api.claimPairing(
      code: code,
      name: name,
      platform: platform,
      appVersion: appVersion,
      capabilities: capabilities,
    );
  }
}
