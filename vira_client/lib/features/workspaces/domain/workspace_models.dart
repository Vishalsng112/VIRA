import '../../../generated/api/api.dart';

class JobEvent {
  const JobEvent({
    required this.type,
    this.text = '',
    this.status = '',
    this.exitCode,
    this.truncated = false,
  });

  final String type;
  final String text;
  final String status;
  final int? exitCode;
  final bool truncated;

  bool get isDone => type == 'done';
}

class TerminalLine {
  const TerminalLine({required this.text, this.error = false});

  final String text;
  final bool error;
}

class WorkspaceListState {
  const WorkspaceListState({this.items = const [], this.nextCursor});

  final List<WorkspaceSummary> items;
  final String? nextCursor;

  bool get hasMore => nextCursor != null;

  WorkspaceListState copyWith({
    List<WorkspaceSummary>? items,
    String? nextCursor,
    bool clearCursor = false,
  }) {
    return WorkspaceListState(
      items: items ?? this.items,
      nextCursor: clearCursor ? null : (nextCursor ?? this.nextCursor),
    );
  }
}
