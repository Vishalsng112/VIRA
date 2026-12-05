import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/features/chat/application/run_stream_session.dart';
import 'package:vira_client/features/chat/domain/chat_state.dart';
import 'package:vira_client/generated/api/api.dart';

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
  test('reconnects after a drop and skips replayed events', () async {
    final received = <int>[];
    final states = <StreamState>[];
    final lastEventIds = <String?>[];
    var attempt = 0;
    final finished = Completer<void>();
    final session = RunStreamSession(
      reconnectDelay: Duration.zero,
      open: (lastEventId) {
        lastEventIds.add(lastEventId);
        attempt += 1;
        if (attempt == 1) {
          return Stream.fromIterable([
            frame(1, 'run.started', {}),
            frame(2, 'assistant.delta', {'text': 'Hello'}),
          ]);
        }
        return Stream.fromIterable([
          frame(2, 'assistant.delta', {'text': 'Hello'}),
          frame(3, 'assistant.delta', {'text': ' world'}),
          frame(4, 'run.finished', {'text': 'Hello world'}),
        ]);
      },
      onEvent: (event) => received.add(event.sequence),
      onState: (state) {
        states.add(state);
        if (state == StreamState.finished && !finished.isCompleted) {
          finished.complete();
        }
      },
    );
    session.start();
    await finished.future.timeout(const Duration(seconds: 2));
    await session.dispose();
    expect(received, [1, 2, 3, 4]);
    expect(lastEventIds.first, isNull);
    expect(lastEventIds.last, '2');
    expect(states, contains(StreamState.reconnecting));
    expect(states.last, StreamState.finished);
  });

  test('stops reconnecting after the attempt limit', () async {
    final states = <StreamState>[];
    final session = RunStreamSession(
      reconnectDelay: Duration.zero,
      maxAttempts: 1,
      open: (lastEventId) => Stream.error(Exception('offline')),
      onEvent: (event) {},
      onState: states.add,
    );
    session.start();
    await Future<void>.delayed(const Duration(milliseconds: 50));
    await session.dispose();
    expect(states.last, StreamState.failed);
  });
}
