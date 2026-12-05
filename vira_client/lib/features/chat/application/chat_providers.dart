import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/preferences.dart';
import '../../../core/network/providers.dart';
import '../data/chat_repository_impl.dart';
import '../data/draft_store.dart';
import '../domain/chat_repository.dart';

final chatRepositoryProvider = Provider<ChatRepository>(
  (ref) => ChatRepositoryImpl(ref.watch(apiClientProvider)),
);

final draftStoreProvider = Provider<DraftStore>(
  (ref) => DraftStore(ref.watch(sharedPreferencesProvider.future)),
);
