import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/providers.dart';
import '../../../generated/api/api.dart';
import 'session_controller.dart';

final bootstrapProvider = FutureProvider<BootstrapResponse?>((ref) async {
  final session = ref.watch(sessionProvider);
  if (!session.isAuthenticated) {
    return null;
  }
  return ref.read(apiClientProvider).bootstrap();
});
