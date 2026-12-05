enum ChatRole { user, assistant, system, tool }

enum ChatMessageState { sent, streaming, failed }

class ToolActivity {
  const ToolActivity({
    required this.callId,
    required this.tool,
    this.input = const {},
    this.output = '',
    this.ok = true,
    this.error = '',
  });

  final String callId;
  final String tool;
  final Map<String, dynamic> input;
  final String output;
  final bool ok;
  final String error;
}

class ChatMessage {
  const ChatMessage({
    required this.id,
    required this.role,
    required this.content,
    this.createdAt = '',
    this.runId,
    this.state = ChatMessageState.sent,
    this.activities = const [],
  });

  final String id;
  final ChatRole role;
  final String content;
  final String createdAt;
  final String? runId;
  final ChatMessageState state;
  final List<ToolActivity> activities;

  bool get isUser => role == ChatRole.user;

  ChatMessage copyWith({
    String? id,
    String? content,
    ChatMessageState? state,
    String? runId,
    List<ToolActivity>? activities,
  }) {
    return ChatMessage(
      id: id ?? this.id,
      role: role,
      content: content ?? this.content,
      createdAt: createdAt,
      runId: runId ?? this.runId,
      state: state ?? this.state,
      activities: activities ?? this.activities,
    );
  }
}
