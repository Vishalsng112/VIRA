import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/features/chat/application/chat_reducer.dart';
import 'package:vira_client/features/chat/domain/chat_message.dart';
import 'package:vira_client/features/chat/domain/chat_state.dart';
import 'package:vira_client/generated/api/api.dart';

RunEventDto event(
  int sequence,
  String type, [
  Map<String, dynamic> payload = const {},
]) {
  return RunEventDto(
    sequence: sequence,
    type: type,
    runId: 'run-1',
    payload: payload,
  );
}

void main() {
  const reducer = ChatReducer();

  test('reduces a recorded run into a finished assistant message', () {
    var state = const ChatState(
      conversationId: 'conversation-1',
      messages: [
        ChatMessage(id: 'user-1', role: ChatRole.user, content: 'hello'),
        ChatMessage(
          id: 'run-run-1',
          role: ChatRole.assistant,
          content: '',
          runId: 'run-1',
          state: ChatMessageState.streaming,
        ),
      ],
      streamState: StreamState.connecting,
      activeRunId: 'run-1',
    );
    final events = [
      event(1, 'run.started', {'agent': 'chat'}),
      event(2, 'assistant.delta', {'text': 'Hello'}),
      event(3, 'tool.call', {
        'call_id': 'call-1',
        'tool': 'dev.exec',
        'input': {'command': 'ls'},
        'output': 'README.md',
        'ok': true,
        'error': '',
      }),
      event(4, 'assistant.delta', {'text': ' world'}),
      event(5, 'run.finished', {'text': 'Hello world'}),
    ];
    for (final item in events) {
      state = reducer.reduce(state, item);
    }
    expect(state.streamState, StreamState.finished);
    expect(state.activeRunId, isNull);
    expect(state.lastSequence, 5);
    expect(state.messages.length, 2);
    final assistant = state.messages.last;
    expect(assistant.content, 'Hello world');
    expect(assistant.state, ChatMessageState.sent);
    expect(assistant.activities.length, 1);
    expect(assistant.activities.first.tool, 'dev.exec');
  });

  test('ignores replayed events', () {
    var state = const ChatState(
      conversationId: 'conversation-1',
      lastSequence: 5,
      messages: [
        ChatMessage(
          id: 'run-run-1',
          role: ChatRole.assistant,
          content: 'Hello world',
          runId: 'run-1',
        ),
      ],
    );
    final next = reducer.reduce(
      state,
      event(5, 'assistant.delta', {'text': 'Hello world'}),
    );
    expect(identical(next, state), true);
    expect(next.messages.single.content, 'Hello world');
  });

  test('approval events set and clear the pending approval', () {
    var state = const ChatState();
    state = reducer.reduce(
      state,
      event(1, 'approval.required', {
        'approval_id': 'approval-1',
        'tool': 'dev.reset',
        'resource': 'workspace',
        'reason': 'destructive',
      }),
    );
    expect(state.pendingApproval?.approvalId, 'approval-1');
    state = reducer.reduce(
      state,
      event(2, 'approval.resolved', {'approval_id': 'approval-1'}),
    );
    expect(state.pendingApproval, isNull);
  });
}
