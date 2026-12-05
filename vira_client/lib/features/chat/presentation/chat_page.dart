import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/components/app_empty_state.dart';
import '../../../core/design/tokens/spacing.dart';
import '../application/chat_controller.dart';
import '../application/conversations_controller.dart';
import '../domain/chat_state.dart';
import 'approval_card.dart';
import 'chat_composer.dart';
import 'conversation_list.dart';
import 'message_bubble.dart';

class ChatPage extends ConsumerStatefulWidget {
  const ChatPage({super.key});

  @override
  ConsumerState<ChatPage> createState() => _ChatPageState();
}

class _ChatPageState extends ConsumerState<ChatPage> {
  final _composer = TextEditingController();
  final _scroll = ScrollController();

  @override
  void dispose() {
    _composer.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _select(String conversationId, {bool closeSheet = false}) async {
    if (closeSheet && mounted) {
      Navigator.of(context).pop();
    }
    await ref.read(chatProvider.notifier).open(conversationId);
    _scrollToEnd();
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.animateTo(
          _scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      }
    });
  }

  void _openConversations() {
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) => SizedBox(
        height: 520,
        child: ConversationListPanel(
          selectedId: ref.read(chatProvider).conversationId,
          onSelected: (id) => _select(id, closeSheet: true),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final chat = ref.watch(chatProvider);
    ref.listen(chatProvider.select((state) => state.draft), (previous, next) {
      if (_composer.text != next) {
        _composer.value = TextEditingValue(
          text: next,
          selection: TextSelection.collapsed(offset: next.length),
        );
      }
    });
    ref.listen(
      chatProvider.select((state) => state.messages.length),
      (previous, next) => _scrollToEnd(),
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        final wide = constraints.maxWidth >= 900;
        if (wide) {
          return Row(
            children: [
              SizedBox(
                width: 300,
                child: ConversationListPanel(
                  selectedId: chat.conversationId,
                  onSelected: _select,
                ),
              ),
              const VerticalDivider(width: 1),
              Expanded(child: _buildChatPane(context, chat)),
            ],
          );
        }
        return Column(
          children: [
            Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: ViraSpacing.sm,
                vertical: ViraSpacing.xs,
              ),
              child: Row(
                children: [
                  IconButton(
                    onPressed: _openConversations,
                    icon: const Icon(Icons.forum_outlined),
                    tooltip: 'Conversations',
                  ),
                  const SizedBox(width: ViraSpacing.xxs),
                  Text('Chat', style: Theme.of(context).textTheme.titleLarge),
                ],
              ),
            ),
            Expanded(child: _buildChatPane(context, chat)),
          ],
        );
      },
    );
  }

  Widget _buildChatPane(BuildContext context, ChatState chat) {
    if (chat.conversationId == null) {
      return Column(
        children: [
          Expanded(
            child: AppEmptyState(
              title: 'Chat',
              message: 'Select a conversation or start a new one.',
              icon: Icons.forum_outlined,
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(ViraSpacing.md),
            child: FilledButton.icon(
              onPressed: () async {
                final conversation = await ref
                    .read(conversationsProvider.notifier)
                    .create();
                await _select(conversation.conversationId);
              },
              icon: const Icon(Icons.add),
              label: const Text('New chat'),
            ),
          ),
        ],
      );
    }
    return Column(
      children: [
        Expanded(
          child: chat.messages.isEmpty
              ? const AppEmptyState(
                  title: 'Empty conversation',
                  message: 'Send a message to start the run.',
                  icon: Icons.chat_bubble_outline,
                )
              : ListView.builder(
                  controller: _scroll,
                  padding: const EdgeInsets.all(ViraSpacing.md),
                  itemCount: chat.messages.length,
                  itemBuilder: (context, index) =>
                      MessageBubble(message: chat.messages[index]),
                ),
        ),
        if (chat.error != null)
          Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: ViraSpacing.md,
              vertical: ViraSpacing.xs,
            ),
            child: Text(
              chat.error!,
              style: Theme.of(context).textTheme.bodySmall
                  ?.copyWith(color: Theme.of(context).colorScheme.error),
            ),
          ),
        if (chat.pendingApproval != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: ViraSpacing.md),
            child: ApprovalCard(
              approval: chat.pendingApproval!,
              onApprove: () => ref.read(chatProvider.notifier).approve(),
              onDeny: () => ref.read(chatProvider.notifier).deny(),
            ),
          ),
        ChatComposer(
          controller: _composer,
          streaming: chat.isStreaming,
          failed:
              chat.streamState == StreamState.failed ||
              chat.streamState == StreamState.cancelled,
          onChanged: ref.read(chatProvider.notifier).setDraft,
          onSend: () => ref.read(chatProvider.notifier).send(_composer.text),
          onCancel: () => ref.read(chatProvider.notifier).cancel(),
          onRetry: () => ref.read(chatProvider.notifier).retry(),
        ),
      ],
    );
  }
}
