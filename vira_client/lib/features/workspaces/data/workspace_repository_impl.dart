import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/workspace_models.dart';
import '../domain/workspace_repository.dart';

class WorkspaceRepositoryImpl implements WorkspaceRepository {
  WorkspaceRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<PageWorkspaceSummary> list({String? cursor}) {
    return _api.workspaces(cursor: cursor);
  }

  @override
  Future<WorkspaceSummary> create(String name) => _api.createWorkspace(name);

  @override
  Future<WorkspaceSummary> get(String workspaceId) =>
      _api.workspace(workspaceId);

  @override
  Future<WorkspaceSummary> rename(String workspaceId, String name) {
    return _api.renameWorkspace(workspaceId, name);
  }

  @override
  Future<void> delete(String workspaceId) => _api.deleteWorkspace(workspaceId);

  @override
  Future<PageWorkspaceFileEntry> files(
    String workspaceId, {
    String path = '',
    String? cursor,
  }) {
    return _api.workspaceFiles(workspaceId, path: path, cursor: cursor);
  }

  @override
  Future<WorkspaceFileContent> readFile(String workspaceId, String path) {
    return _api.readWorkspaceFile(workspaceId, path);
  }

  @override
  Future<WorkspaceFileContent> writeFile(
    String workspaceId,
    String path,
    String content,
  ) {
    return _api.writeWorkspaceFile(workspaceId, path, content);
  }

  @override
  Future<void> deleteFile(String workspaceId, String path) {
    return _api.deleteWorkspaceFile(workspaceId, path);
  }

  @override
  Future<EnvironmentStatus> environment(String workspaceId) {
    return _api.environment(workspaceId);
  }

  @override
  Future<EnvironmentStatus> startEnvironment(String workspaceId) {
    return _api.startEnvironment(workspaceId);
  }

  @override
  Future<EnvironmentStatus> stopEnvironment(String workspaceId) {
    return _api.stopEnvironment(workspaceId);
  }

  @override
  Future<EnvironmentStatus> resetEnvironment(String workspaceId) {
    return _api.resetEnvironment(workspaceId);
  }

  @override
  Future<JobHandle> exec(String workspaceId, String command) {
    return _api.execCommand(workspaceId, command);
  }

  @override
  Stream<JobEvent> streamJob(String workspaceId, String jobId) async* {
    await for (final event in _api.streamJob(workspaceId, jobId)) {
      if (event.event == 'stdout') {
        yield JobEvent(
          type: 'stdout',
          text: event.data['text']?.toString() ?? '',
        );
      } else if (event.event == 'done') {
        yield JobEvent(
          type: 'done',
          status: event.data['status']?.toString() ?? '',
          exitCode: (event.data['exit_code'] as num?)?.toInt(),
          truncated: event.data['truncated'] == true,
        );
      }
    }
  }

  @override
  Future<void> cancelJob(String workspaceId, String jobId) {
    return _api.cancelJob(workspaceId, jobId);
  }

  @override
  Future<PageWorkspaceSnapshot> snapshots(
    String workspaceId, {
    String? cursor,
  }) {
    return _api.snapshots(workspaceId, cursor: cursor);
  }

  @override
  Future<WorkspaceSnapshot> createSnapshot(String workspaceId, String label) {
    return _api.createSnapshot(workspaceId, label);
  }

  @override
  Future<void> restoreSnapshot(String workspaceId, String snapshotId) {
    return _api.restoreSnapshot(workspaceId, snapshotId);
  }

  @override
  Future<void> deleteSnapshot(String workspaceId, String snapshotId) {
    return _api.deleteSnapshot(workspaceId, snapshotId);
  }
}
