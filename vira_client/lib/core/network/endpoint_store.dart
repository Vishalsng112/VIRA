import 'package:shared_preferences/shared_preferences.dart';

import '../config/app_config.dart';

class EndpointStore {
  EndpointStore(this._preferences);

  final SharedPreferences _preferences;

  String read() =>
      _preferences.getString(endpointStorageKey) ?? defaultServerUrl;

  Future<void> write(String baseUrl) async {
    await _preferences.setString(endpointStorageKey, baseUrl);
  }
}
