import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/features/chat/application/chat_reducer.dart';
import 'package:vira_client/features/chat/domain/chat_message.dart';
import 'package:vira_client/features/chat/domain/chat_state.dart';
import 'package:vira_client/generated/api/api.dart';

void main() {
  test('reducer keeps a bounded budget for a long streamed run', () {
    const reducer = ChatReducer();
    var state = const ChatState(
      conversationId: 'conversation-1',
      messages: [
        ChatMessage(
          id: 'run-run-1',
          role: ChatRole.assistant,
          content: '',
          runId: 'run-1',
        ),
      ],
    );
    final stopwatch = Stopwatch()..start();
    for (var sequence = 1; sequence <= 5000; sequence += 1) {
      state = reducer.reduce(
        state,
        RunEventDto(
          sequence: sequence,
          type: 'assistant.delta',
          runId: 'run-1',
          payload: {'text': 'token '},
        ),
      );
    }
    stopwatch.stop();
    expect(state.messages.length, 1);
    expect(state.lastSequence, 5000);
    expect(stopwatch.elapsed, lessThan(const Duration(seconds: 3)));
  });
}
