import '../../../generated/api/api.dart';

abstract interface class KnowledgeRepository {
  Future<PageKnowledgeItemDto> search(String query, {String scopes = ''});
  Future<PageKnowledgeItemDto> items({String? cursor});
  Future<KnowledgeItemDto> create({
    required String content,
    String scope = 'personal',
    String kind = 'note',
    String title = '',
  });
  Future<KnowledgeItemDto> update(
    String itemId,
    String content, {
    String note = '',
  });
  Future<void> deprecate(String itemId);
  Future<void> feedback(String itemId, {required bool useful});
  Future<PageKnowledgeRevision> revisions(String itemId);
  Future<KnowledgeItemDto> rollback(String itemId, int version);
  Future<PageDocumentSummary> documents({String? cursor});
  Future<DocumentSummary> upload(
    String filename,
    List<int> bytes, {
    String title = '',
    String source = '',
  });
  Future<void> deleteDocument(String documentId);
}
