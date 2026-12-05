import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../../../generated/api/api.dart';

class DeviceCredential {
  const DeviceCredential({
    required this.deviceId,
    required this.credential,
    required this.name,
  });

  final String deviceId;
  final String credential;
  final String name;
}

class DeviceCredentialStore {
  DeviceCredentialStore(this._storage);

  static const String credentialKey = 'vira.device.credential';
  static const String deviceIdKey = 'vira.device.id';
  static const String nameKey = 'vira.device.name';

  final FlutterSecureStorage _storage;

  Future<void> save(DeviceRegistration registration) async {
    await _storage.write(key: credentialKey, value: registration.credential);
    await _storage.write(key: deviceIdKey, value: registration.device.deviceId);
    await _storage.write(key: nameKey, value: registration.device.name);
  }

  Future<DeviceCredential?> read() async {
    final credential = await _storage.read(key: credentialKey);
    final deviceId = await _storage.read(key: deviceIdKey);
    if (credential == null || deviceId == null) {
      return null;
    }
    final name = await _storage.read(key: nameKey) ?? '';
    return DeviceCredential(
      deviceId: deviceId,
      credential: credential,
      name: name,
    );
  }

  Future<void> clear() async {
    await _storage.delete(key: credentialKey);
    await _storage.delete(key: deviceIdKey);
    await _storage.delete(key: nameKey);
  }
}
