import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/features/devices/application/devices_controller.dart';
import 'package:vira_client/features/devices/domain/device_repository.dart';
import 'package:vira_client/generated/api/api.dart';

class FakeDeviceRepository implements DeviceRepository {
  final List<Device> items = [
    const Device(
      deviceId: 'dev-1',
      userId: 1,
      name: 'Laptop',
      platform: 'linux',
      status: 'active',
    ),
    const Device(
      deviceId: 'dev-2',
      userId: 1,
      name: 'Phone',
      platform: 'android',
      status: 'active',
    ),
  ];
  final Map<String, bool> consentValues = {'app_usage': true};

  @override
  Future<PageDevice> devices({String? cursor}) async {
    return PageDevice(items: List.of(items));
  }

  @override
  Future<Device> get(String deviceId) async {
    return items.firstWhere((item) => item.deviceId == deviceId);
  }

  @override
  Future<Device> update(
    String deviceId, {
    String? name,
    String? visibility,
  }) async {
    return get(deviceId);
  }

  @override
  Future<void> revoke(String deviceId) async {
    items.removeWhere((item) => item.deviceId == deviceId);
  }

  @override
  Future<PageInsightSummary> insights(String deviceId, {int days = 30}) async {
    return PageInsightSummary(
      items: [
        InsightSummary(
          deviceId: deviceId,
          day: '2026-12-05',
          focusMinutes: 90,
          screenMinutes: 120,
          eventCount: 12,
        ),
      ],
    );
  }

  @override
  Future<PageTrendPoint> trend(String deviceId, {int days = 30}) async {
    return const PageTrendPoint(
      items: [
        TrendPoint(day: '2026-12-05', focusMinutes: 90, screenMinutes: 120),
      ],
    );
  }

  @override
  Future<PageConsent> consent(String deviceId) async {
    return PageConsent(
      items: [
        for (final entry in consentValues.entries)
          Consent(
            deviceId: deviceId,
            eventType: entry.key,
            granted: entry.value,
          ),
      ],
    );
  }

  @override
  Future<Consent> setConsent(
    String deviceId, {
    required String eventType,
    required bool granted,
  }) async {
    consentValues[eventType] = granted;
    return Consent(deviceId: deviceId, eventType: eventType, granted: granted);
  }

  @override
  Future<PageDeviceCommand> commands(String deviceId) async {
    return const PageDeviceCommand(items: []);
  }

  @override
  Future<DeviceCommand> createCommand(
    String deviceId, {
    required String commandType,
    Map<String, dynamic> payload = const {},
  }) async {
    return DeviceCommand(
      commandId: 'command-1',
      deviceId: deviceId,
      commandType: commandType,
      status: 'queued',
    );
  }

  @override
  Future<PairingSession> createPairing({
    String deviceName = '',
    int ttlSeconds = 600,
  }) async {
    return const PairingSession(
      pairingId: 'pairing-1',
      userId: 1,
      code: 'ABC123',
      expiresAt: '2026-12-05T00:10:00Z',
    );
  }

  @override
  Future<PairingSession> pairing(String pairingId) async {
    return const PairingSession(
      pairingId: 'pairing-1',
      userId: 1,
      code: 'ABC123',
      expiresAt: '2026-12-05T00:10:00Z',
      status: 'pending',
    );
  }

  @override
  Future<void> cancelPairing(String pairingId) async {}

  @override
  Future<DeviceRegistration> claim({
    required String code,
    required String name,
    required String platform,
    String appVersion = '',
    List<String> capabilities = const [],
  }) async {
    return DeviceRegistration(
      credential: 'device-credential',
      device: Device(
        deviceId: 'dev-3',
        userId: 1,
        name: name,
        platform: platform,
        status: 'active',
      ),
    );
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('device list, consent, pairing and credential storage', () async {
    FlutterSecureStorage.setMockInitialValues({});
    final repository = FakeDeviceRepository();
    final container = ProviderContainer(
      overrides: [deviceRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(devicesProvider, (previous, next) {});
    addTearDown(subscription.close);
    for (var index = 0; index < 100; index += 1) {
      if (!container.read(devicesProvider).loading) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    final initial = container.read(devicesProvider);
    expect(initial.error, isNull, reason: initial.error);
    expect(initial.devices.length, 2);

    await container.read(devicesProvider.notifier).select('dev-1');
    expect(container.read(devicesProvider).selected?.name, 'Laptop');
    expect(container.read(devicesProvider).insights.length, 1);
    expect(container.read(devicesProvider).trend.length, 1);
    expect(container.read(devicesProvider).consents['app_usage'], true);

    await container
        .read(devicesProvider.notifier)
        .setConsent('screen_session', true);
    expect(container.read(devicesProvider).consents['screen_session'], true);

    final pairing = await container
        .read(devicesProvider.notifier)
        .createPairing(deviceName: 'VIRA Client');
    expect(pairing?.code, 'ABC123');

    final claimed = await container
        .read(devicesProvider.notifier)
        .claim(code: 'ABC123', name: 'This device', platform: 'linux');
    expect(claimed, true);
    final stored = await container.read(deviceCredentialStoreProvider).read();
    expect(stored?.credential, 'device-credential');
    expect(container.read(devicesProvider).credential?.deviceId, 'dev-3');

    await container.read(devicesProvider.notifier).revoke('dev-3');
    expect(
      container
          .read(devicesProvider)
          .devices
          .any((item) => item.deviceId == 'dev-3'),
      false,
    );
  });
}
