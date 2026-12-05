import '../../../generated/api/api.dart';

abstract interface class ChatRepository {
  Future<PageConversationSummary> conversations({String? cursor});
  Future<ConversationSummary> createConversation(String title);
  Future<PageMessageDto> messages(String conversationId, {String? cursor});
  Future<SendReceipt> sendMessage(
    String conversationId,
    String content, {
    String idempotencyKey = '',
  });
  Future<void> cancelRun(String runId);
  Future<Run> resumeRun(String runId);
  Stream<ServerSentEvent> streamRun(String runId, {String? lastEventId});
  Future<List<ApprovalDto>> approvals();
  Future<ApprovalDto> approve(String approvalId);
  Future<ApprovalDto> deny(String approvalId, {String reason = ''});
}
