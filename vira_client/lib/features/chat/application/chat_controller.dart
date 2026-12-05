import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../generated/api/api.dart';
import '../domain/chat_message.dart';
import '../domain/chat_repository.dart';
import '../domain/chat_state.dart';
import 'chat_providers.dart';
import 'chat_reducer.dart';
import 'run_stream_session.dart';

final chatProvider = NotifierProvider.autoDispose<ChatController, ChatState>(
  ChatController.new,
);

class ChatController extends AutoDisposeNotifier<ChatState> {
  final ChatReducer _reducer = const ChatReducer();
  RunStreamSession? _session;

  @override
  ChatState build() {
    ref.onDispose(() {
      unawaited(_session?.dispose() ?? Future<void>.value());
    });
    return const ChatState();
  }

  ChatRepository get _repository => ref.read(chatRepositoryProvider);

  Future<void> open(String conversationId) async {
    await _session?.dispose();
    _session = null;
    state = ChatState(conversationId: conversationId);
    try {
      final page = await _repository.messages(conversationId);
      final draft = await ref.read(draftStoreProvider).read(conversationId);
      state = state.copyWith(
        messages: page.items.reversed.map(_fromDto).toList(),
        draft: draft,
        hasMore: page.nextCursor != null,
        nextCursor: page.nextCursor,
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> loadOlder() async {
    final conversationId = state.conversationId;
    final cursor = state.nextCursor;
    if (conversationId == null || cursor == null) {
      return;
    }
    try {
      final page = await _repository.messages(conversationId, cursor: cursor);
      final older = page.items.reversed.map(_fromDto).toList();
      state = state.copyWith(
        messages: [...older, ...state.messages],
        hasMore: page.nextCursor != null,
        nextCursor: page.nextCursor,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> send(String content, {bool appendUser = true}) async {
    final text = content.trim();
    if (text.isEmpty || state.isStreaming) {
      return;
    }
    var conversationId = state.conversationId;
    try {
      if (conversationId == null || conversationId.isEmpty) {
        final created = await _repository.createConversation('New chat');
        conversationId = created.conversationId;
        state = state.copyWith(conversationId: conversationId);
      }
      final localId = 'local-${DateTime.now().microsecondsSinceEpoch}';
      final messages = [...state.messages];
      if (appendUser) {
        messages.add(
          ChatMessage(id: localId, role: ChatRole.user, content: text),
        );
      }
      state = state.copyWith(
        messages: messages,
        streamState: StreamState.connecting,
        draft: '',
        clearError: true,
      );
      await ref.read(draftStoreProvider).clear(conversationId);
      final receipt = await _repository.sendMessage(
        conversationId,
        text,
        idempotencyKey: DateTime.now().microsecondsSinceEpoch.toString(),
      );
      final updated = [...state.messages];
      final index = updated.indexWhere((item) => item.id == localId);
      if (index >= 0) {
        updated[index] = updated[index].copyWith(id: receipt.messageId);
      }
      updated.add(
        ChatMessage(
          id: 'run-${receipt.runId}',
          role: ChatRole.assistant,
          content: '',
          runId: receipt.runId,
          state: ChatMessageState.streaming,
        ),
      );
      state = state.copyWith(
        messages: updated,
        activeRunId: receipt.runId,
        streamState: StreamState.connecting,
        lastSequence: 0,
      );
      _start(receipt.runId);
    } catch (error) {
      state = state.copyWith(
        streamState: StreamState.failed,
        error: error.toString(),
      );
    }
  }

  Future<void> retry() async {
    final userMessages = state.messages.where((item) => item.isUser).toList();
    if (userMessages.isEmpty) {
      return;
    }
    final content = userMessages.last.content;
    state = state.copyWith(
      messages: state.messages
          .where((item) => item.state != ChatMessageState.failed)
          .toList(),
      clearError: true,
    );
    await send(content, appendUser: false);
  }

  Future<void> cancel() async {
    final runId = state.activeRunId;
    if (runId == null) {
      return;
    }
    await _repository.cancelRun(runId);
    await _session?.dispose();
    _session = null;
    state = state.copyWith(streamState: StreamState.cancelled, clearRun: true);
  }

  Future<void> approve() async {
    final approval = state.pendingApproval;
    if (approval == null) {
      return;
    }
    await _repository.approve(approval.approvalId);
    state = state.copyWith(clearApproval: true);
  }

  Future<void> deny() async {
    final approval = state.pendingApproval;
    if (approval == null) {
      return;
    }
    await _repository.deny(approval.approvalId);
    state = state.copyWith(clearApproval: true);
  }

  void setDraft(String value) {
    state = state.copyWith(draft: value);
    final conversationId = state.conversationId;
    if (conversationId != null) {
      unawaited(ref.read(draftStoreProvider).write(conversationId, value));
    }
  }

  void _start(String runId) {
    unawaited(_session?.dispose() ?? Future<void>.value());
    final session = RunStreamSession(
      open: (lastEventId) =>
          _repository.streamRun(runId, lastEventId: lastEventId),
      onEvent: (event) {
        state = _reducer.reduce(state, event);
      },
      onState: (streamState) {
        state = state.copyWith(streamState: streamState);
      },
    );
    _session = session;
    session.start();
  }

  ChatMessage _fromDto(MessageDto message) {
    return ChatMessage(
      id: message.messageId,
      role: _role(message.role),
      content: message.content,
      createdAt: message.createdAt ?? '',
      runId: message.runId,
    );
  }

  ChatRole _role(String value) {
    return switch (value) {
      'user' => ChatRole.user,
      'assistant' => ChatRole.assistant,
      'tool' => ChatRole.tool,
      _ => ChatRole.system,
    };
  }
}
