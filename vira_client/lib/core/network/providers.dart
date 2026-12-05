import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api_client.dart';
import 'auth_events.dart';
import 'endpoint_controller.dart';
import 'token_store.dart';
import '../../generated/api/api.dart';

final secureStorageProvider = Provider<FlutterSecureStorage>(
  (ref) => const FlutterSecureStorage(),
);

final tokenStoreProvider = Provider<TokenStore>(
  (ref) => TokenStore(ref.watch(secureStorageProvider)),
);

final endpointProvider = NotifierProvider<EndpointController, EndpointState>(
  EndpointController.new,
);

final authEventsProvider = Provider<AuthEvents>((ref) => AuthEvents());

final generatedApiProvider = Provider<GeneratedApiClient>((ref) {
  final baseUrl = ref.watch(endpointProvider.select((state) => state.baseUrl));
  return GeneratedApiClient(
    baseUrl: baseUrl,
    tokenProvider: () => ref.read(tokenStoreProvider).token,
  );
});

final apiClientProvider = Provider<ApiClient>(
  (ref) => ApiClient(
    ref.watch(generatedApiProvider),
    onUnauthorized: () => ref.read(authEventsProvider).notifyUnauthorized(),
  ),
);
