import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vira_client/app/shell/navigation_manifest.dart';
import 'package:vira_client/core/config/app_config.dart';
import 'package:vira_client/core/network/health_probe.dart';
import 'package:vira_client/core/network/preferences.dart';
import 'package:vira_client/core/network/providers.dart';
import 'package:vira_client/features/auth/auth.dart';
import 'package:vira_client/generated/api/api.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'support/fake_server.dart';

class FakeProbe extends HealthProbe {
  FakeProbe(this.result);

  bool result;

  @override
  Future<bool> check(String baseUrl) async => result;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  Future<ProviderContainer> buildContainer({
    required MockClient client,
    required SharedPreferences preferences,
    HealthProbe? probe,
  }) async {
    final container = ProviderContainer(
      overrides: [
        sharedPreferencesProvider.overrideWith((ref) async => preferences),
        generatedApiProvider.overrideWith(
          (ref) => GeneratedApiClient(
            baseUrl: 'http://test',
            tokenProvider: () => ref.read(tokenStoreProvider).token,
            transport: client,
          ),
        ),
        if (probe != null) healthProbeProvider.overrideWithValue(probe),
      ],
    );
    addTearDown(container.dispose);
    return container;
  }

  Future<void> settle(ProviderContainer container) async {
    for (var index = 0; index < 100; index += 1) {
      if (!container.read(sessionProvider).loading) {
        return;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
  }

  test('login then bootstrap degrades unavailable modules', () async {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    final client = MockClient((request) async {
      switch (request.url.path) {
        case '/app/v1/auth/login':
          return jsonResponse(loginJson());
        case '/app/v1/auth/me':
          return jsonResponse(userJson());
        case '/app/v1/bootstrap':
          return jsonResponse(
            bootstrapJson(devEnvironment: false, knowledge: false),
          );
      }
      return jsonResponse({'error': 'missing'}, status: 404);
    });
    final container = await buildContainer(
      client: client,
      preferences: preferences,
    );
    await container.read(sessionProvider.notifier).login('admin', 'password');
    expect(container.read(sessionProvider).isAuthenticated, true);
    expect(container.read(tokenStoreProvider).token, 'token');
    final bootstrap = await container.read(bootstrapProvider.future);
    expect(bootstrap, isNotNull);
    final modules = visibleModules(bootstrap!.capabilities);
    expect(modules.map((module) => module.id), [
      'chat',
      'devices',
      'notifications',
      'settings',
    ]);
  });

  test('stored session restores through me', () async {
    FlutterSecureStorage.setMockInitialValues({
      sessionStorageKey: 'stored-token',
    });
    SharedPreferences.setMockInitialValues({
      endpointStorageKey: 'http://saved.example:8000',
    });
    final preferences = await SharedPreferences.getInstance();
    final client = MockClient((request) async {
      if (request.url.path == '/app/v1/auth/me') {
        return jsonResponse(userJson());
      }
      return jsonResponse({'error': 'missing'}, status: 404);
    });
    final container = await buildContainer(
      client: client,
      preferences: preferences,
    );
    await settle(container);
    expect(container.read(sessionProvider).isAuthenticated, true);
    expect(container.read(sessionProvider).token, 'stored-token');
    expect(
      container.read(endpointProvider).baseUrl,
      'http://saved.example:8000',
    );
  });

  test('revoked session locks and clears the token', () async {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    var revoked = false;
    final client = MockClient((request) async {
      switch (request.url.path) {
        case '/app/v1/auth/login':
          return jsonResponse(loginJson());
        case '/app/v1/auth/me':
          if (revoked) {
            return jsonResponse({
              'error': {'code': 'auth.invalid', 'message': 'revoked'},
            }, status: 401);
          }
          return jsonResponse(userJson());
      }
      return jsonResponse({'error': 'missing'}, status: 404);
    });
    final container = await buildContainer(
      client: client,
      preferences: preferences,
    );
    await container.read(sessionProvider.notifier).login('admin', 'password');
    expect(container.read(sessionProvider).isAuthenticated, true);
    revoked = true;
    await expectLater(
      container.read(apiClientProvider).me(),
      throwsA(isA<ApiException>()),
    );
    expect(container.read(sessionProvider).isLocked, true);
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(container.read(tokenStoreProvider).token, isNull);
  });

  test('endpoint health check persists a normalized URL', () async {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    final probe = FakeProbe(true);
    final client = MockClient((request) async {
      return jsonResponse({'error': 'missing'}, status: 404);
    });
    final container = await buildContainer(
      client: client,
      preferences: preferences,
      probe: probe,
    );
    final healthy = await container
        .read(endpointProvider.notifier)
        .updateAndCheck('192.168.1.20:8000');
    expect(healthy, true);
    expect(
      container.read(endpointProvider).baseUrl,
      'http://192.168.1.20:8000',
    );
    expect(
      preferences.getString(endpointStorageKey),
      'http://192.168.1.20:8000',
    );
    probe.result = false;
    final failed = await container.read(endpointProvider.notifier).check();
    expect(failed, false);
    expect(container.read(endpointProvider).error, isNotNull);
  });
}
