import '../../../generated/api/api.dart';
import 'workspace_models.dart';

abstract interface class WorkspaceRepository {
  Future<PageWorkspaceSummary> list({String? cursor});
  Future<WorkspaceSummary> create(String name);
  Future<WorkspaceSummary> get(String workspaceId);
  Future<WorkspaceSummary> rename(String workspaceId, String name);
  Future<void> delete(String workspaceId);

  Future<PageWorkspaceFileEntry> files(
    String workspaceId, {
    String path = '',
    String? cursor,
  });
  Future<WorkspaceFileContent> readFile(String workspaceId, String path);
  Future<WorkspaceFileContent> writeFile(
    String workspaceId,
    String path,
    String content,
  );
  Future<void> deleteFile(String workspaceId, String path);

  Future<EnvironmentStatus> environment(String workspaceId);
  Future<EnvironmentStatus> startEnvironment(String workspaceId);
  Future<EnvironmentStatus> stopEnvironment(String workspaceId);
  Future<EnvironmentStatus> resetEnvironment(String workspaceId);

  Future<JobHandle> exec(String workspaceId, String command);
  Stream<JobEvent> streamJob(String workspaceId, String jobId);
  Future<void> cancelJob(String workspaceId, String jobId);

  Future<PageWorkspaceSnapshot> snapshots(String workspaceId, {String? cursor});
  Future<WorkspaceSnapshot> createSnapshot(String workspaceId, String label);
  Future<void> restoreSnapshot(String workspaceId, String snapshotId);
  Future<void> deleteSnapshot(String workspaceId, String snapshotId);
}
