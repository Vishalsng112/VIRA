import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/knowledge_repository.dart';

class KnowledgeRepositoryImpl implements KnowledgeRepository {
  KnowledgeRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<PageKnowledgeItemDto> search(
    String query, {
    String scopes = '',
  }) async {
    if (scopes.isEmpty) {
      return _api.searchKnowledge(query);
    }
    return _api.knowledgeSearch(query, scopes: scopes);
  }

  @override
  Future<PageKnowledgeItemDto> items({String? cursor}) {
    return _api.knowledgeItems(cursor: cursor);
  }

  @override
  Future<KnowledgeItemDto> create({
    required String content,
    String scope = 'personal',
    String kind = 'note',
    String title = '',
  }) {
    return _api.createKnowledge(
      content: content,
      scope: scope,
      kind: kind,
      title: title,
    );
  }

  @override
  Future<KnowledgeItemDto> update(
    String itemId,
    String content, {
    String note = '',
  }) {
    return _api.updateKnowledge(itemId, content, note: note);
  }

  @override
  Future<void> deprecate(String itemId) => _api.deprecateKnowledge(itemId);

  @override
  Future<void> feedback(String itemId, {required bool useful}) {
    return _api.knowledgeFeedback(itemId, useful: useful);
  }

  @override
  Future<PageKnowledgeRevision> revisions(String itemId) {
    return _api.knowledgeRevisions(itemId);
  }

  @override
  Future<KnowledgeItemDto> rollback(String itemId, int version) {
    return _api.rollbackKnowledge(itemId, version);
  }

  @override
  Future<PageDocumentSummary> documents({String? cursor}) {
    return _api.documents(cursor: cursor);
  }

  @override
  Future<DocumentSummary> upload(
    String filename,
    List<int> bytes, {
    String title = '',
    String source = '',
  }) {
    return _api.uploadDocument(filename, bytes, title: title, source: source);
  }

  @override
  Future<void> deleteDocument(String documentId) {
    return _api.deleteDocument(documentId);
  }
}
