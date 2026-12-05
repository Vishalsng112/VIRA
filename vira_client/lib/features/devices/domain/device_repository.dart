import '../../../generated/api/api.dart';

abstract interface class DeviceRepository {
  Future<PageDevice> devices({String? cursor});
  Future<Device> get(String deviceId);
  Future<Device> update(String deviceId, {String? name, String? visibility});
  Future<void> revoke(String deviceId);
  Future<PageInsightSummary> insights(String deviceId, {int days = 30});
  Future<PageTrendPoint> trend(String deviceId, {int days = 30});
  Future<PageConsent> consent(String deviceId);
  Future<Consent> setConsent(
    String deviceId, {
    required String eventType,
    required bool granted,
  });
  Future<PageDeviceCommand> commands(String deviceId);
  Future<DeviceCommand> createCommand(
    String deviceId, {
    required String commandType,
    Map<String, dynamic> payload = const {},
  });
  Future<PairingSession> createPairing({
    String deviceName = '',
    int ttlSeconds = 600,
  });
  Future<PairingSession> pairing(String pairingId);
  Future<void> cancelPairing(String pairingId);
  Future<DeviceRegistration> claim({
    required String code,
    required String name,
    required String platform,
    String appVersion = '',
    List<String> capabilities = const [],
  });
}
