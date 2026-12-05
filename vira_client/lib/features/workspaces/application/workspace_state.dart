import '../../../generated/api/api.dart';

class WorkspaceState {
  const WorkspaceState({
    this.workspaceId,
    this.workspace,
    this.files = const [],
    this.selectedPath,
    this.fileContent,
    this.fileTruncated = false,
    this.environment,
    this.snapshots = const [],
    this.terminal = '',
    this.jobId,
    this.running = false,
    this.loading = false,
    this.error,
    this.exitCode,
  });

  final String? workspaceId;
  final WorkspaceSummary? workspace;
  final List<WorkspaceFileEntry> files;
  final String? selectedPath;
  final String? fileContent;
  final bool fileTruncated;
  final EnvironmentStatus? environment;
  final List<WorkspaceSnapshot> snapshots;
  final String terminal;
  final String? jobId;
  final bool running;
  final bool loading;
  final String? error;
  final int? exitCode;

  WorkspaceState copyWith({
    String? workspaceId,
    WorkspaceSummary? workspace,
    List<WorkspaceFileEntry>? files,
    String? selectedPath,
    String? fileContent,
    bool? fileTruncated,
    EnvironmentStatus? environment,
    List<WorkspaceSnapshot>? snapshots,
    String? terminal,
    String? jobId,
    bool? running,
    bool? loading,
    String? error,
    int? exitCode,
    bool clearFile = false,
    bool clearJob = false,
    bool clearExit = false,
    bool clearError = false,
  }) {
    return WorkspaceState(
      workspaceId: workspaceId ?? this.workspaceId,
      workspace: workspace ?? this.workspace,
      files: files ?? this.files,
      selectedPath: clearFile ? null : (selectedPath ?? this.selectedPath),
      fileContent: clearFile ? null : (fileContent ?? this.fileContent),
      fileTruncated: clearFile ? false : (fileTruncated ?? this.fileTruncated),
      environment: environment ?? this.environment,
      snapshots: snapshots ?? this.snapshots,
      terminal: terminal ?? this.terminal,
      jobId: clearJob ? null : (jobId ?? this.jobId),
      running: running ?? this.running,
      loading: loading ?? this.loading,
      error: clearError ? null : (error ?? this.error),
      exitCode: clearExit ? null : (exitCode ?? this.exitCode),
    );
  }
}
