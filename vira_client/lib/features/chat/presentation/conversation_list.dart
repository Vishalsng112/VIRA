import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/tokens/spacing.dart';
import '../../../generated/api/api.dart';
import '../application/conversations_controller.dart';

class ConversationListPanel extends ConsumerWidget {
  const ConversationListPanel({
    super.key,
    required this.selectedId,
    required this.onSelected,
  });

  final String? selectedId;
  final ValueChanged<String> onSelected;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final conversations = ref.watch(conversationsProvider);
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: () async {
                final conversation = await ref
                    .read(conversationsProvider.notifier)
                    .create();
                onSelected(conversation.conversationId);
              },
              icon: const Icon(Icons.add),
              label: const Text('New chat'),
            ),
          ),
        ),
        Expanded(
          child: conversations.when(
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (error, stack) => Padding(
              padding: const EdgeInsets.all(ViraSpacing.md),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Text(
                    'Could not load conversations',
                    style: theme.textTheme.titleMedium,
                  ),
                  const SizedBox(height: ViraSpacing.xs),
                  Text(error.toString(), style: theme.textTheme.bodySmall),
                  const SizedBox(height: ViraSpacing.sm),
                  OutlinedButton(
                    onPressed: () =>
                        ref.read(conversationsProvider.notifier).refresh(),
                    child: const Text('Retry'),
                  ),
                ],
              ),
            ),
            data: (page) => page.items.isEmpty
                ? Center(
                    child: Text(
                      'No conversations yet.',
                      style: theme.textTheme.bodyMedium,
                    ),
                  )
                : ListView.builder(
                    itemCount: page.items.length + (page.hasMore ? 1 : 0),
                    itemBuilder: (context, index) {
                      if (index >= page.items.length) {
                        return TextButton(
                          onPressed: () => ref
                              .read(conversationsProvider.notifier)
                              .loadMore(),
                          child: const Text('Load more'),
                        );
                      }
                      final item = page.items[index];
                      return _ConversationTile(
                        conversation: item,
                        selected: item.conversationId == selectedId,
                        onTap: () => onSelected(item.conversationId),
                      );
                    },
                  ),
          ),
        ),
      ],
    );
  }
}

class _ConversationTile extends StatelessWidget {
  const _ConversationTile({
    required this.conversation,
    required this.selected,
    required this.onTap,
  });

  final ConversationSummary conversation;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListTile(
      selected: selected,
      selectedTileColor: theme.colorScheme.primaryContainer,
      title: Text(
        conversation.title.isEmpty ? 'Untitled chat' : conversation.title,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: Text(
        conversation.lastMessagePreview ?? '',
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      ),
      onTap: onTap,
    );
  }
}
