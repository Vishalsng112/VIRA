import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/chat_repository.dart';

class ChatRepositoryImpl implements ChatRepository {
  ChatRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<PageConversationSummary> conversations({String? cursor}) {
    return _api.conversations(cursor: cursor);
  }

  @override
  Future<ConversationSummary> createConversation(String title) {
    return _api.createConversation(title: title);
  }

  @override
  Future<PageMessageDto> messages(String conversationId, {String? cursor}) {
    return _api.messages(conversationId, cursor: cursor);
  }

  @override
  Future<SendReceipt> sendMessage(
    String conversationId,
    String content, {
    String idempotencyKey = '',
  }) {
    return _api.sendMessage(
      conversationId,
      content,
      idempotencyKey: idempotencyKey,
    );
  }

  @override
  Future<void> cancelRun(String runId) => _api.cancelRun(runId);

  @override
  Future<Run> resumeRun(String runId) => _api.resumeRun(runId);

  @override
  Stream<ServerSentEvent> streamRun(String runId, {String? lastEventId}) {
    return _api.runStream(runId, lastEventId: lastEventId);
  }

  @override
  Future<List<ApprovalDto>> approvals() async {
    final page = await _api.approvals();
    return page.items;
  }

  @override
  Future<ApprovalDto> approve(String approvalId) => _api.approve(approvalId);

  @override
  Future<ApprovalDto> deny(String approvalId, {String reason = ''}) {
    return _api.deny(approvalId, reason: reason);
  }
}
