import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/providers.dart';
import '../../../generated/api/api.dart';
import '../data/knowledge_repository_impl.dart';
import '../domain/knowledge_repository.dart';

final knowledgeRepositoryProvider = Provider<KnowledgeRepository>(
  (ref) => KnowledgeRepositoryImpl(ref.watch(apiClientProvider)),
);

class KnowledgeState {
  const KnowledgeState({
    this.items = const [],
    this.documents = const [],
    this.results = const [],
    this.query = '',
    this.loading = false,
    this.searching = false,
    this.error,
    this.nextItemsCursor,
    this.nextDocumentsCursor,
  });

  final List<KnowledgeItemDto> items;
  final List<DocumentSummary> documents;
  final List<KnowledgeItemDto> results;
  final String query;
  final bool loading;
  final bool searching;
  final String? error;
  final String? nextItemsCursor;
  final String? nextDocumentsCursor;

  KnowledgeState copyWith({
    List<KnowledgeItemDto>? items,
    List<DocumentSummary>? documents,
    List<KnowledgeItemDto>? results,
    String? query,
    bool? loading,
    bool? searching,
    String? error,
    String? nextItemsCursor,
    String? nextDocumentsCursor,
    bool clearError = false,
  }) {
    return KnowledgeState(
      items: items ?? this.items,
      documents: documents ?? this.documents,
      results: results ?? this.results,
      query: query ?? this.query,
      loading: loading ?? this.loading,
      searching: searching ?? this.searching,
      error: clearError ? null : (error ?? this.error),
      nextItemsCursor: nextItemsCursor ?? this.nextItemsCursor,
      nextDocumentsCursor: nextDocumentsCursor ?? this.nextDocumentsCursor,
    );
  }
}

final knowledgeProvider =
    NotifierProvider.autoDispose<KnowledgeController, KnowledgeState>(
      KnowledgeController.new,
    );

class KnowledgeController extends AutoDisposeNotifier<KnowledgeState> {
  @override
  KnowledgeState build() {
    unawaited(Future.microtask(load));
    return const KnowledgeState(loading: true);
  }

  KnowledgeRepository get _repository => ref.read(knowledgeRepositoryProvider);

  Future<void> load() async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      final items = await _repository.items();
      final documents = await _repository.documents();
      state = state.copyWith(
        items: items.items,
        documents: documents.items,
        nextItemsCursor: items.nextCursor,
        nextDocumentsCursor: documents.nextCursor,
        loading: false,
      );
    } catch (error) {
      state = state.copyWith(loading: false, error: error.toString());
    }
  }

  Future<void> search(String query) async {
    final text = query.trim();
    if (text.isEmpty) {
      state = state.copyWith(results: const [], query: '');
      return;
    }
    state = state.copyWith(query: text, searching: true, clearError: true);
    try {
      final page = await _repository.search(text);
      state = state.copyWith(results: page.items, searching: false);
    } catch (error) {
      state = state.copyWith(searching: false, error: error.toString());
    }
  }

  Future<void> create({
    required String content,
    required String title,
    String scope = 'personal',
    String kind = 'note',
  }) async {
    try {
      await _repository.create(
        content: content,
        title: title,
        scope: scope,
        kind: kind,
      );
      final page = await _repository.items();
      state = state.copyWith(items: page.items, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> update(String itemId, String content, {String note = ''}) async {
    try {
      final updated = await _repository.update(itemId, content, note: note);
      state = state.copyWith(
        items: [
          for (final item in state.items)
            if (item.itemId == itemId) updated else item,
        ],
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> deprecate(String itemId) async {
    try {
      await _repository.deprecate(itemId);
      state = state.copyWith(
        items: state.items.where((item) => item.itemId != itemId).toList(),
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> upload(
    String filename,
    List<int> bytes, {
    String title = '',
    String source = '',
  }) async {
    try {
      await _repository.upload(filename, bytes, title: title, source: source);
      final page = await _repository.documents();
      state = state.copyWith(documents: page.items, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> deleteDocument(String documentId) async {
    try {
      await _repository.deleteDocument(documentId);
      state = state.copyWith(
        documents: state.documents
            .where((item) => item.documentId != documentId)
            .toList(),
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }
}
