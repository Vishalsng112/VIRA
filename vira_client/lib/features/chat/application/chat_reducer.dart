import '../../../generated/api/api.dart';
import '../domain/chat_message.dart';
import '../domain/chat_state.dart';

class ChatReducer {
  const ChatReducer();

  ChatState reduce(ChatState state, RunEventDto event) {
    if (event.sequence <= state.lastSequence) {
      return state;
    }
    final payload = event.payload ?? const <String, dynamic>{};
    final sequence = event.sequence;
    switch (event.type) {
      case 'run.started':
        return state.copyWith(
          streamState: StreamState.streaming,
          lastSequence: sequence,
        );
      case 'assistant.delta':
        return state.copyWith(
          messages: _appendText(
            state.messages,
            event.runId,
            payload['text']?.toString() ?? '',
          ),
          streamState: StreamState.streaming,
          lastSequence: sequence,
        );
      case 'tool.call':
        return state.copyWith(
          messages: _appendTool(state.messages, event.runId, payload),
          lastSequence: sequence,
        );
      case 'approval.required':
        return state.copyWith(
          pendingApproval: PendingApproval(
            approvalId: payload['approval_id']?.toString() ?? '',
            tool: payload['tool']?.toString() ?? '',
            resource: payload['resource']?.toString() ?? '',
            reason: payload['reason']?.toString() ?? '',
            arguments:
                (payload['arguments'] as Map?)?.cast<String, dynamic>() ??
                const {},
          ),
          lastSequence: sequence,
        );
      case 'approval.resolved':
        final approvalId = payload['approval_id']?.toString();
        final matches = state.pendingApproval?.approvalId == approvalId;
        return state.copyWith(clearApproval: matches, lastSequence: sequence);
      case 'run.finished':
        final text = payload['text']?.toString() ?? '';
        return state.copyWith(
          messages: _finish(
            state.messages,
            event.runId,
            text,
            ChatMessageState.sent,
          ),
          streamState: StreamState.finished,
          lastSequence: sequence,
          clearRun: true,
          clearApproval: true,
        );
      case 'run.failed':
        final error =
            payload['error']?.toString() ??
            payload['message']?.toString() ??
            'run failed';
        final existing = state.messages
            .where((item) => item.id == 'run-${event.runId}')
            .map((item) => item.content)
            .toList();
        return state.copyWith(
          messages: _finish(
            state.messages,
            event.runId,
            existing.isEmpty ? '' : existing.first,
            ChatMessageState.failed,
          ),
          streamState: StreamState.failed,
          error: error,
          lastSequence: sequence,
          clearRun: true,
          clearApproval: true,
        );
      default:
        return state.copyWith(lastSequence: sequence);
    }
  }

  List<ChatMessage> _appendText(
    List<ChatMessage> messages,
    String runId,
    String text,
  ) {
    if (text.isEmpty) {
      return messages;
    }
    final id = 'run-$runId';
    final index = messages.indexWhere((item) => item.id == id);
    if (index < 0) {
      return [
        ...messages,
        ChatMessage(
          id: id,
          role: ChatRole.assistant,
          content: text,
          runId: runId,
          state: ChatMessageState.streaming,
        ),
      ];
    }
    final current = messages[index];
    final content = current.content.isEmpty
        ? text
        : (text == current.content || current.content.endsWith(text)
              ? current.content
              : '${current.content}\n$text');
    final updated = current.copyWith(
      content: content,
      state: ChatMessageState.streaming,
    );
    return [
      for (var position = 0; position < messages.length; position += 1)
        if (position == index) updated else messages[position],
    ];
  }

  List<ChatMessage> _appendTool(
    List<ChatMessage> messages,
    String runId,
    Map<String, dynamic> payload,
  ) {
    final id = 'run-$runId';
    final index = messages.indexWhere((item) => item.id == id);
    final activity = ToolActivity(
      callId: payload['call_id']?.toString() ?? '',
      tool: payload['tool']?.toString() ?? '',
      input: (payload['input'] as Map?)?.cast<String, dynamic>() ?? const {},
      output: payload['output']?.toString() ?? '',
      ok: payload['ok'] != false,
      error: payload['error']?.toString() ?? '',
    );
    if (index < 0) {
      return [
        ...messages,
        ChatMessage(
          id: id,
          role: ChatRole.assistant,
          content: '',
          runId: runId,
          state: ChatMessageState.streaming,
          activities: [activity],
        ),
      ];
    }
    final current = messages[index];
    final exists = current.activities.any(
      (item) => item.callId == activity.callId,
    );
    final updated = current.copyWith(
      activities: exists
          ? current.activities
          : [...current.activities, activity],
    );
    return [
      for (var position = 0; position < messages.length; position += 1)
        if (position == index) updated else messages[position],
    ];
  }

  List<ChatMessage> _finish(
    List<ChatMessage> messages,
    String runId,
    String text,
    ChatMessageState messageState,
  ) {
    final id = 'run-$runId';
    final index = messages.indexWhere((item) => item.id == id);
    if (index < 0) {
      return [
        ...messages,
        ChatMessage(
          id: id,
          role: ChatRole.assistant,
          content: text,
          runId: runId,
          state: messageState,
        ),
      ];
    }
    final current = messages[index];
    final updated = current.copyWith(
      content: text.isEmpty ? current.content : text,
      state: messageState,
    );
    return [
      for (var position = 0; position < messages.length; position += 1)
        if (position == index) updated else messages[position],
    ];
  }
}
