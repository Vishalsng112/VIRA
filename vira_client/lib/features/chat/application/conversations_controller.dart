import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../generated/api/api.dart';
import 'chat_providers.dart';

class ConversationListState {
  const ConversationListState({this.items = const [], this.nextCursor});

  final List<ConversationSummary> items;
  final String? nextCursor;

  bool get hasMore => nextCursor != null;

  ConversationListState copyWith({
    List<ConversationSummary>? items,
    String? nextCursor,
    bool clearCursor = false,
  }) {
    return ConversationListState(
      items: items ?? this.items,
      nextCursor: clearCursor ? null : (nextCursor ?? this.nextCursor),
    );
  }
}

final conversationsProvider =
    AsyncNotifierProvider.autoDispose<
      ConversationsController,
      ConversationListState
    >(ConversationsController.new);

class ConversationsController
    extends AutoDisposeAsyncNotifier<ConversationListState> {
  @override
  Future<ConversationListState> build() async {
    final page = await ref.watch(chatRepositoryProvider).conversations();
    return ConversationListState(
      items: page.items,
      nextCursor: page.nextCursor,
    );
  }

  Future<ConversationSummary> create() async {
    final repository = ref.read(chatRepositoryProvider);
    final conversation = await repository.createConversation('New chat');
    final current = state.valueOrNull ?? const ConversationListState();
    state = AsyncData(
      current.copyWith(items: [conversation, ...current.items]),
    );
    return conversation;
  }

  Future<void> loadMore() async {
    final current = state.valueOrNull;
    final cursor = current?.nextCursor;
    if (current == null || cursor == null) {
      return;
    }
    final page = await ref
        .read(chatRepositoryProvider)
        .conversations(cursor: cursor);
    state = AsyncData(
      current.copyWith(
        items: [...current.items, ...page.items],
        nextCursor: page.nextCursor,
        clearCursor: page.nextCursor == null,
      ),
    );
  }

  Future<void> refresh() async {
    state = const AsyncLoading();
    state = await AsyncValue.guard(() async {
      final page = await ref.read(chatRepositoryProvider).conversations();
      return ConversationListState(
        items: page.items,
        nextCursor: page.nextCursor,
      );
    });
  }
}
