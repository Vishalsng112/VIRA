import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../generated/api/api.dart';
import '../domain/workspace_models.dart';
import 'workspace_providers.dart';

final workspacesProvider =
    AsyncNotifierProvider.autoDispose<WorkspacesController, WorkspaceListState>(
      WorkspacesController.new,
    );

class WorkspacesController
    extends AutoDisposeAsyncNotifier<WorkspaceListState> {
  @override
  Future<WorkspaceListState> build() async {
    final page = await ref.watch(workspaceRepositoryProvider).list();
    return WorkspaceListState(items: page.items, nextCursor: page.nextCursor);
  }

  Future<WorkspaceSummary> create(String name) async {
    final workspace = await ref.read(workspaceRepositoryProvider).create(name);
    final current = state.valueOrNull ?? const WorkspaceListState();
    state = AsyncData(current.copyWith(items: [workspace, ...current.items]));
    return workspace;
  }

  Future<void> loadMore() async {
    final current = state.valueOrNull;
    final cursor = current?.nextCursor;
    if (current == null || cursor == null) {
      return;
    }
    final page = await ref
        .read(workspaceRepositoryProvider)
        .list(cursor: cursor);
    state = AsyncData(
      current.copyWith(
        items: [...current.items, ...page.items],
        nextCursor: page.nextCursor,
        clearCursor: page.nextCursor == null,
      ),
    );
  }

  Future<void> refresh() async {
    state = const AsyncLoading();
    state = await AsyncValue.guard(() async {
      final page = await ref.read(workspaceRepositoryProvider).list();
      return WorkspaceListState(items: page.items, nextCursor: page.nextCursor);
    });
  }

  Future<void> remove(String workspaceId) async {
    await ref.read(workspaceRepositoryProvider).delete(workspaceId);
    final current = state.valueOrNull ?? const WorkspaceListState();
    state = AsyncData(
      current.copyWith(
        items: current.items
            .where((item) => item.workspaceId != workspaceId)
            .toList(),
      ),
    );
  }
}
