import 'chat_message.dart';

enum StreamState {
  idle,
  connecting,
  streaming,
  reconnecting,
  finished,
  failed,
  cancelled,
}

class PendingApproval {
  const PendingApproval({
    required this.approvalId,
    required this.tool,
    required this.resource,
    this.reason = '',
    this.arguments = const {},
  });

  final String approvalId;
  final String tool;
  final String resource;
  final String reason;
  final Map<String, dynamic> arguments;
}

class ChatState {
  const ChatState({
    this.conversationId,
    this.messages = const [],
    this.streamState = StreamState.idle,
    this.activeRunId,
    this.pendingApproval,
    this.error,
    this.draft = '',
    this.lastSequence = 0,
    this.hasMore = false,
    this.nextCursor,
  });

  final String? conversationId;
  final List<ChatMessage> messages;
  final StreamState streamState;
  final String? activeRunId;
  final PendingApproval? pendingApproval;
  final String? error;
  final String draft;
  final int lastSequence;
  final bool hasMore;
  final String? nextCursor;

  bool get isStreaming =>
      streamState == StreamState.connecting ||
      streamState == StreamState.streaming ||
      streamState == StreamState.reconnecting;

  ChatState copyWith({
    String? conversationId,
    List<ChatMessage>? messages,
    StreamState? streamState,
    String? activeRunId,
    PendingApproval? pendingApproval,
    String? error,
    String? draft,
    int? lastSequence,
    bool? hasMore,
    String? nextCursor,
    bool clearRun = false,
    bool clearApproval = false,
    bool clearError = false,
  }) {
    return ChatState(
      conversationId: conversationId ?? this.conversationId,
      messages: messages ?? this.messages,
      streamState: streamState ?? this.streamState,
      activeRunId: clearRun ? null : (activeRunId ?? this.activeRunId),
      pendingApproval: clearApproval
          ? null
          : (pendingApproval ?? this.pendingApproval),
      error: clearError ? null : (error ?? this.error),
      draft: draft ?? this.draft,
      lastSequence: lastSequence ?? this.lastSequence,
      hasMore: hasMore ?? this.hasMore,
      nextCursor: nextCursor ?? this.nextCursor,
    );
  }
}
