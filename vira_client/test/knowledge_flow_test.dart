import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/features/knowledge/application/knowledge_controller.dart';
import 'package:vira_client/features/knowledge/domain/knowledge_repository.dart';
import 'package:vira_client/generated/api/api.dart';

class FakeKnowledgeRepository implements KnowledgeRepository {
  final List<KnowledgeItemDto> itemList = [
    const KnowledgeItemDto(
      itemId: 'item-1',
      title: 'Refund policy',
      excerpt: 'Refunds within thirty days.',
      scope: 'personal',
      kind: 'fact',
      status: 'verified',
    ),
    const KnowledgeItemDto(
      itemId: 'item-2',
      title: 'Deploy steps',
      excerpt: 'Build then deploy.',
      scope: 'agent',
      kind: 'procedure',
      status: 'verified',
    ),
  ];
  final List<DocumentSummary> documentList = [
    const DocumentSummary(
      documentId: 'doc-1',
      title: 'Handbook',
      version: 1,
      chunkCount: 4,
    ),
  ];

  @override
  Future<PageKnowledgeItemDto> search(
    String query, {
    String scopes = '',
  }) async {
    return PageKnowledgeItemDto(
      items: [
        KnowledgeItemDto(
          itemId: 'result-1',
          title: query,
          excerpt: 'Mock result for $query',
          scope: 'personal',
          kind: 'note',
          status: 'verified',
          score: 0.75,
        ),
      ],
    );
  }

  @override
  Future<PageKnowledgeItemDto> items({String? cursor}) async {
    return PageKnowledgeItemDto(items: List.of(itemList));
  }

  @override
  Future<KnowledgeItemDto> create({
    required String content,
    String scope = 'personal',
    String kind = 'note',
    String title = '',
  }) async {
    final item = KnowledgeItemDto(
      itemId: 'item-${itemList.length + 1}',
      title: title,
      excerpt: content,
      scope: scope,
      kind: kind,
      status: 'proposed',
    );
    itemList.add(item);
    return item;
  }

  @override
  Future<KnowledgeItemDto> update(
    String itemId,
    String content, {
    String note = '',
  }) async {
    final index = itemList.indexWhere((item) => item.itemId == itemId);
    final updated = KnowledgeItemDto(
      itemId: itemId,
      title: itemList[index].title,
      excerpt: content,
      scope: itemList[index].scope,
      kind: itemList[index].kind,
      status: 'verified',
    );
    itemList[index] = updated;
    return updated;
  }

  @override
  Future<void> deprecate(String itemId) async {
    itemList.removeWhere((item) => item.itemId == itemId);
  }

  @override
  Future<void> feedback(String itemId, {required bool useful}) async {}

  @override
  Future<PageKnowledgeRevision> revisions(String itemId) async {
    return const PageKnowledgeRevision(items: []);
  }

  @override
  Future<KnowledgeItemDto> rollback(String itemId, int version) async {
    return itemList.first;
  }

  @override
  Future<PageDocumentSummary> documents({String? cursor}) async {
    return PageDocumentSummary(items: List.of(documentList));
  }

  @override
  Future<DocumentSummary> upload(
    String filename,
    List<int> bytes, {
    String title = '',
    String source = '',
  }) async {
    final document = DocumentSummary(
      documentId: 'doc-${documentList.length + 1}',
      title: title.isEmpty ? filename : title,
      version: 1,
      chunkCount: 2,
    );
    documentList.add(document);
    return document;
  }

  @override
  Future<void> deleteDocument(String documentId) async {
    documentList.removeWhere((item) => item.documentId == documentId);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('knowledge search, item management and documents', () async {
    final repository = FakeKnowledgeRepository();
    final container = ProviderContainer(
      overrides: [knowledgeRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(
      knowledgeProvider,
      (previous, next) {},
    );
    addTearDown(subscription.close);
    for (var index = 0; index < 100; index += 1) {
      if (!container.read(knowledgeProvider).loading) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    expect(container.read(knowledgeProvider).items.length, 2);
    expect(container.read(knowledgeProvider).documents.length, 1);

    await container.read(knowledgeProvider.notifier).search('refund');
    final results = container.read(knowledgeProvider).results;
    expect(results.single.score, 0.75);

    await container
        .read(knowledgeProvider.notifier)
        .create(content: 'New fact', title: 'New fact');
    expect(container.read(knowledgeProvider).items.length, 3);

    await container
        .read(knowledgeProvider.notifier)
        .update('item-1', 'Updated refund policy');
    expect(
      container
          .read(knowledgeProvider)
          .items
          .firstWhere((item) => item.itemId == 'item-1')
          .excerpt,
      'Updated refund policy',
    );

    await container.read(knowledgeProvider.notifier).deprecate('item-2');
    expect(container.read(knowledgeProvider).items.length, 2);

    await container.read(knowledgeProvider.notifier).upload('notes.txt', [
      1,
      2,
      3,
    ], title: 'Notes');
    expect(container.read(knowledgeProvider).documents.length, 2);

    await container.read(knowledgeProvider.notifier).deleteDocument('doc-1');
    expect(container.read(knowledgeProvider).documents.length, 1);
  });
}
