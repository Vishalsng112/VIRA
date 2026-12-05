import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../domain/workspace_models.dart';
import '../domain/workspace_repository.dart';
import 'workspace_providers.dart';
import 'workspace_state.dart';

final workspaceProvider =
    NotifierProvider.autoDispose<WorkspaceController, WorkspaceState>(
      WorkspaceController.new,
    );

class WorkspaceController extends AutoDisposeNotifier<WorkspaceState> {
  static const int _outputLimit = 200000;

  StreamSubscription<JobEvent>? _subscription;

  @override
  WorkspaceState build() {
    ref.onDispose(() {
      unawaited(_subscription?.cancel() ?? Future<void>.value());
    });
    return const WorkspaceState();
  }

  WorkspaceRepository get _repository => ref.read(workspaceRepositoryProvider);

  Future<void> load(String workspaceId) async {
    if (state.workspaceId == workspaceId && state.workspace != null) {
      return;
    }
    state = WorkspaceState(workspaceId: workspaceId, loading: true);
    try {
      final workspace = await _repository.get(workspaceId);
      final filePage = await _repository.files(workspaceId);
      final environment = await _repository.environment(workspaceId);
      final snapshotPage = await _repository.snapshots(workspaceId);
      state = state.copyWith(
        workspace: workspace,
        files: filePage.items,
        environment: environment,
        snapshots: snapshotPage.items,
        loading: false,
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(loading: false, error: error.toString());
    }
  }

  Future<void> refreshFiles() async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      final page = await _repository.files(workspaceId);
      state = state.copyWith(files: page.items);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> openFile(String path) async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      final file = await _repository.readFile(workspaceId, path);
      state = state.copyWith(
        selectedPath: path,
        fileContent: file.content,
        fileTruncated: file.truncated == true,
        clearError: true,
      );
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> saveFile(String path, String content) async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      final file = await _repository.writeFile(workspaceId, path, content);
      state = state.copyWith(
        selectedPath: path,
        fileContent: file.content,
        fileTruncated: false,
        clearError: true,
      );
      await refreshFiles();
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> deleteFile(String path) async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      await _repository.deleteFile(workspaceId, path);
      final selected = state.selectedPath == path;
      state = state.copyWith(clearFile: selected);
      await refreshFiles();
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> startEnvironment() async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      final environment = await _repository.startEnvironment(workspaceId);
      state = state.copyWith(environment: environment, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> stopEnvironment() async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      final environment = await _repository.stopEnvironment(workspaceId);
      state = state.copyWith(environment: environment, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> resetEnvironment() async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      final environment = await _repository.resetEnvironment(workspaceId);
      state = state.copyWith(environment: environment, clearError: true);
      await refreshFiles();
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> runCommand(String command) async {
    final workspaceId = state.workspaceId;
    final text = command.trim();
    if (workspaceId == null || text.isEmpty || state.running) {
      return;
    }
    await _subscription?.cancel();
    _subscription = null;
    state = state.copyWith(
      running: true,
      terminal: _append(state.terminal, '\$ $text\n'),
      clearJob: true,
      clearExit: true,
      clearError: true,
    );
    try {
      final handle = await _repository.exec(workspaceId, text);
      state = state.copyWith(jobId: handle.jobId);
      _subscription = _repository
          .streamJob(workspaceId, handle.jobId)
          .listen(
            _onJobEvent,
            onError: (Object error) {
              state = state.copyWith(running: false, error: error.toString());
            },
            onDone: () {
              if (state.running) {
                state = state.copyWith(running: false);
              }
            },
          );
    } catch (error) {
      state = state.copyWith(running: false, error: error.toString());
    }
  }

  Future<void> cancelCommand() async {
    final workspaceId = state.workspaceId;
    final jobId = state.jobId;
    if (workspaceId == null || jobId == null) {
      return;
    }
    await _subscription?.cancel();
    _subscription = null;
    try {
      await _repository.cancelJob(workspaceId, jobId);
    } catch (_) {
      state = state.copyWith(running: false);
      return;
    }
    state = state.copyWith(
      running: false,
      terminal: _append(state.terminal, '\n[cancelled]\n'),
      clearJob: true,
      clearExit: true,
    );
  }

  void clearTerminal() {
    state = state.copyWith(terminal: '', clearJob: true);
  }

  Future<void> createSnapshot(String label) async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      await _repository.createSnapshot(workspaceId, label);
      final page = await _repository.snapshots(workspaceId);
      state = state.copyWith(snapshots: page.items, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> restoreSnapshot(String snapshotId) async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      await _repository.restoreSnapshot(workspaceId, snapshotId);
      final page = await _repository.snapshots(workspaceId);
      state = state.copyWith(snapshots: page.items, clearError: true);
      await refreshFiles();
      if (state.selectedPath != null) {
        await openFile(state.selectedPath!);
      }
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  Future<void> deleteSnapshot(String snapshotId) async {
    final workspaceId = state.workspaceId;
    if (workspaceId == null) {
      return;
    }
    try {
      await _repository.deleteSnapshot(workspaceId, snapshotId);
      final page = await _repository.snapshots(workspaceId);
      state = state.copyWith(snapshots: page.items, clearError: true);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }

  void _onJobEvent(JobEvent event) {
    if (event.isDone) {
      final status = event.status.isEmpty ? 'done' : event.status;
      state = state.copyWith(
        running: false,
        exitCode: event.exitCode,
        terminal: _append(
          state.terminal,
          '\n[$status${event.exitCode == null ? '' : ' ${event.exitCode}'}]\n',
        ),
        clearJob: true,
      );
      return;
    }
    if (event.text.isNotEmpty) {
      state = state.copyWith(terminal: _append(state.terminal, event.text));
    }
  }

  String _append(String current, String value) {
    final combined = '$current$value';
    if (combined.length <= _outputLimit) {
      return combined;
    }
    return '...output truncated...\n${combined.substring(combined.length - _outputLimit)}';
  }
}
