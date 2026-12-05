import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vira_client/core/network/preferences.dart';
import 'package:vira_client/features/chat/application/chat_controller.dart';
import 'package:vira_client/features/chat/application/chat_providers.dart';
import 'package:vira_client/features/chat/domain/chat_repository.dart';
import 'package:vira_client/features/chat/domain/chat_state.dart';
import 'package:vira_client/generated/api/api.dart';

class FakeChatRepository implements ChatRepository {
  @override
  Future<PageConversationSummary> conversations({String? cursor}) async {
    return const PageConversationSummary(items: []);
  }

  @override
  Future<ConversationSummary> createConversation(String title) async {
    return const ConversationSummary(
      agentId: 'chat',
      conversationId: 'conversation-1',
      title: 'New chat',
    );
  }

  @override
  Future<PageMessageDto> messages(
    String conversationId, {
    String? cursor,
  }) async {
    return const PageMessageDto(items: []);
  }

  @override
  Future<SendReceipt> sendMessage(
    String conversationId,
    String content, {
    String idempotencyKey = '',
  }) async {
    return const SendReceipt(
      messageId: 'message-1',
      runId: 'run-1',
      streamUrl: '/app/v1/runs/run-1/stream',
      status: 'queued',
    );
  }

  @override
  Future<void> cancelRun(String runId) async {}

  @override
  Future<Run> resumeRun(String runId) async {
    return const Run(
      runId: 'run-1',
      conversationId: 'conversation-1',
      userId: 1,
    );
  }

  @override
  Stream<ServerSentEvent> streamRun(String runId, {String? lastEventId}) {
    return Stream.fromIterable([
      frame(1, 'run.started', {}),
      frame(2, 'assistant.delta', {'text': 'Hello'}),
      frame(3, 'tool.call', {
        'call_id': 'call-1',
        'tool': 'dev.exec',
        'input': {'command': 'ls'},
        'output': 'ok',
        'ok': true,
      }),
      frame(4, 'run.finished', {'text': 'Hello'}),
    ]);
  }

  @override
  Future<List<ApprovalDto>> approvals() async => const [];

  @override
  Future<ApprovalDto> approve(String approvalId) async {
    return ApprovalDto(approvalId: approvalId);
  }

  @override
  Future<ApprovalDto> deny(String approvalId, {String reason = ''}) async {
    return ApprovalDto(approvalId: approvalId);
  }
}

ServerSentEvent frame(int sequence, String type, Map<String, dynamic> payload) {
  return ServerSentEvent(
    id: '$sequence',
    event: type,
    data: {
      'sequence': sequence,
      'type': type,
      'run_id': 'run-1',
      'payload': payload,
    },
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('send drives a recorded run to a finished chat', () async {
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    final container = ProviderContainer(
      overrides: [
        chatRepositoryProvider.overrideWithValue(FakeChatRepository()),
        sharedPreferencesProvider.overrideWith((ref) async => preferences),
      ],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(chatProvider, (previous, next) {});
    addTearDown(subscription.close);
    final controller = container.read(chatProvider.notifier);
    await controller.open('conversation-1');
    await controller.send('hello');
    for (var index = 0; index < 100; index += 1) {
      if (container.read(chatProvider).streamState == StreamState.finished) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    final state = container.read(chatProvider);
    expect(state.streamState, StreamState.finished);
    expect(state.messages.length, 2);
    expect(state.messages.first.content, 'hello');
    expect(state.messages.last.content, 'Hello');
    expect(state.messages.last.activities.length, 1);
    expect(state.messages.last.activities.first.tool, 'dev.exec');
  });

  test('draft is persisted per conversation', () async {
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    final container = ProviderContainer(
      overrides: [
        chatRepositoryProvider.overrideWithValue(FakeChatRepository()),
        sharedPreferencesProvider.overrideWith((ref) async => preferences),
      ],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(chatProvider, (previous, next) {});
    addTearDown(subscription.close);
    final controller = container.read(chatProvider.notifier);
    await controller.open('conversation-1');
    controller.setDraft('half-written message');
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(
      preferences.getString('vira.draft.conversation-1'),
      'half-written message',
    );
    expect(container.read(chatProvider).draft, 'half-written message');
  });
}
