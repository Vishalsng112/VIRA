import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/features/workspaces/application/workspace_controller.dart';
import 'package:vira_client/features/workspaces/application/workspace_providers.dart';
import 'package:vira_client/features/workspaces/domain/workspace_models.dart';
import 'package:vira_client/features/workspaces/domain/workspace_repository.dart';
import 'package:vira_client/generated/api/api.dart';

class FakeWorkspaceRepository implements WorkspaceRepository {
  final Map<String, String> contents = {
    'README.md': '# Workspace',
    'app.py': 'print("hello")',
  };
  final List<WorkspaceSnapshot> snapshotItems = [
    const WorkspaceSnapshot(
      snapshotId: 'snap-1',
      workspaceId: 'ws-1',
      userId: 1,
      label: 'initial',
      createdAt: '2026-12-05T00:00:00Z',
    ),
  ];
  bool restored = false;
  bool deleted = false;

  WorkspaceSummary get workspace => const WorkspaceSummary(
    workspaceId: 'ws-1',
    name: 'Demo',
    ownerUserId: 1,
    usage: WorkspaceUsageDto(files: 2, bytes: 64),
    environment: EnvironmentStatus(
      state: 'stopped',
      image: 'python:3.12-slim',
      networkEnabled: true,
    ),
  );

  List<WorkspaceFileEntry> get entries => [
    for (final entry in contents.entries)
      WorkspaceFileEntry(
        path: entry.key,
        name: entry.key,
        kind: 'file',
        size: entry.value.length,
      ),
  ];

  @override
  Future<PageWorkspaceSummary> list({String? cursor}) async {
    return PageWorkspaceSummary(items: [workspace]);
  }

  @override
  Future<WorkspaceSummary> create(String name) async => workspace;

  @override
  Future<WorkspaceSummary> get(String workspaceId) async => workspace;

  @override
  Future<WorkspaceSummary> rename(String workspaceId, String name) async {
    return workspace;
  }

  @override
  Future<void> delete(String workspaceId) async {
    deleted = true;
  }

  @override
  Future<PageWorkspaceFileEntry> files(
    String workspaceId, {
    String path = '',
    String? cursor,
  }) async {
    return PageWorkspaceFileEntry(items: entries);
  }

  @override
  Future<WorkspaceFileContent> readFile(String workspaceId, String path) async {
    return WorkspaceFileContent(path: path, content: contents[path] ?? '');
  }

  @override
  Future<WorkspaceFileContent> writeFile(
    String workspaceId,
    String path,
    String content,
  ) async {
    contents[path] = content;
    return WorkspaceFileContent(path: path, content: content);
  }

  @override
  Future<void> deleteFile(String workspaceId, String path) async {
    contents.remove(path);
  }

  @override
  Future<EnvironmentStatus> environment(String workspaceId) async {
    return const EnvironmentStatus(state: 'stopped', image: 'python:3.12-slim');
  }

  @override
  Future<EnvironmentStatus> startEnvironment(String workspaceId) async {
    return const EnvironmentStatus(state: 'running', image: 'python:3.12-slim');
  }

  @override
  Future<EnvironmentStatus> stopEnvironment(String workspaceId) async {
    return const EnvironmentStatus(state: 'stopped', image: 'python:3.12-slim');
  }

  @override
  Future<EnvironmentStatus> resetEnvironment(String workspaceId) async {
    return const EnvironmentStatus(state: 'running', image: 'python:3.12-slim');
  }

  @override
  Future<JobHandle> exec(String workspaceId, String command) async {
    return const JobHandle(jobId: 'job-1', status: 'running');
  }

  @override
  Stream<JobEvent> streamJob(String workspaceId, String jobId) {
    return Stream.fromIterable(const [
      JobEvent(type: 'stdout', text: 'hello\n'),
      JobEvent(type: 'stdout', text: 'world\n'),
      JobEvent(type: 'done', status: 'succeeded', exitCode: 0),
    ]);
  }

  @override
  Future<void> cancelJob(String workspaceId, String jobId) async {}

  @override
  Future<PageWorkspaceSnapshot> snapshots(
    String workspaceId, {
    String? cursor,
  }) async {
    return PageWorkspaceSnapshot(items: List.of(snapshotItems));
  }

  @override
  Future<WorkspaceSnapshot> createSnapshot(
    String workspaceId,
    String label,
  ) async {
    final snapshot = WorkspaceSnapshot(
      snapshotId: 'snap-${snapshotItems.length + 1}',
      workspaceId: workspaceId,
      userId: 1,
      label: label,
      createdAt: '2026-12-05T00:00:00Z',
    );
    snapshotItems.add(snapshot);
    return snapshot;
  }

  @override
  Future<void> restoreSnapshot(String workspaceId, String snapshotId) async {
    restored = true;
    contents['README.md'] = '# Restored';
  }

  @override
  Future<void> deleteSnapshot(String workspaceId, String snapshotId) async {
    snapshotItems.removeWhere((item) => item.snapshotId == snapshotId);
  }
}

void main() {
  test(
    'workspace flow covers files, command streaming and snapshots',
    () async {
      final repository = FakeWorkspaceRepository();
      final container = ProviderContainer(
        overrides: [workspaceRepositoryProvider.overrideWithValue(repository)],
      );
      addTearDown(container.dispose);
      final subscription = container.listen(
        workspaceProvider,
        (previous, next) {},
      );
      addTearDown(subscription.close);
      final controller = container.read(workspaceProvider.notifier);

      await controller.load('ws-1');
      var state = container.read(workspaceProvider);
      expect(state.files.length, 2);
      expect(state.environment?.state, 'stopped');
      expect(state.snapshots.length, 1);

      await controller.openFile('README.md');
      expect(container.read(workspaceProvider).fileContent, '# Workspace');

      await controller.saveFile('README.md', '# Updated');
      state = container.read(workspaceProvider);
      expect(state.fileContent, '# Updated');

      await controller.runCommand('echo hi');
      for (var index = 0; index < 100; index += 1) {
        if (!container.read(workspaceProvider).running) {
          break;
        }
        await Future<void>.delayed(const Duration(milliseconds: 5));
      }
      state = container.read(workspaceProvider);
      expect(state.running, false);
      expect(state.exitCode, 0);
      expect(state.terminal.contains('hello'), true);
      expect(state.terminal.contains('world'), true);

      await controller.createSnapshot('before change');
      expect(container.read(workspaceProvider).snapshots.length, 2);

      await controller.restoreSnapshot('snap-1');
      state = container.read(workspaceProvider);
      expect(repository.restored, true);
      expect(state.fileContent, '# Restored');

      await controller.deleteSnapshot('snap-1');
      expect(container.read(workspaceProvider).snapshots.length, 1);
    },
  );

  test('environment lifecycle updates state', () async {
    final repository = FakeWorkspaceRepository();
    final container = ProviderContainer(
      overrides: [workspaceRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(
      workspaceProvider,
      (previous, next) {},
    );
    addTearDown(subscription.close);
    final controller = container.read(workspaceProvider.notifier);
    await controller.load('ws-1');
    await controller.startEnvironment();
    expect(container.read(workspaceProvider).environment?.state, 'running');
    await controller.stopEnvironment();
    expect(container.read(workspaceProvider).environment?.state, 'stopped');
    await controller.resetEnvironment();
    expect(container.read(workspaceProvider).environment?.state, 'running');
  });
}
