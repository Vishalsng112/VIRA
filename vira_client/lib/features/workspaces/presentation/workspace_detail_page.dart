import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/design/tokens/spacing.dart';
import '../application/workspace_controller.dart';
import 'file_browser.dart';
import 'snapshot_panel.dart';
import 'terminal_panel.dart';

class WorkspaceDetailPage extends ConsumerStatefulWidget {
  const WorkspaceDetailPage({super.key, required this.workspaceId});

  final String workspaceId;

  @override
  ConsumerState<WorkspaceDetailPage> createState() =>
      _WorkspaceDetailPageState();
}

class _WorkspaceDetailPageState extends ConsumerState<WorkspaceDetailPage> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      ref.read(workspaceProvider.notifier).load(widget.workspaceId);
    });
  }

  @override
  void didUpdateWidget(covariant WorkspaceDetailPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.workspaceId != widget.workspaceId) {
      ref.read(workspaceProvider.notifier).load(widget.workspaceId);
    }
  }

  Future<void> _reset() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Reset environment?'),
        content: const Text(
          'The container is recreated. Workspace files are kept.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Reset'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await ref.read(workspaceProvider.notifier).resetEnvironment();
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(workspaceProvider);
    final theme = Theme.of(context);
    final environment = state.environment?.state ?? 'stopped';
    final running = environment == 'running';
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              IconButton(
                onPressed: () => context.go('/workspaces'),
                icon: const Icon(Icons.arrow_back),
                tooltip: 'Workspaces',
              ),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      state.workspace?.name ?? 'Workspace',
                      style: theme.textTheme.titleLarge,
                    ),
                    Text(
                      '${running ? 'running' : 'stopped'} · '
                      '${state.environment?.image ?? ''}',
                      style: theme.textTheme.bodySmall,
                    ),
                  ],
                ),
              ),
              if (running)
                OutlinedButton(
                  onPressed: () =>
                      ref.read(workspaceProvider.notifier).stopEnvironment(),
                  child: const Text('Stop'),
                )
              else
                FilledButton(
                  onPressed: () =>
                      ref.read(workspaceProvider.notifier).startEnvironment(),
                  child: const Text('Start'),
                ),
              const SizedBox(width: ViraSpacing.xs),
              OutlinedButton(onPressed: _reset, child: const Text('Reset')),
            ],
          ),
        ),
        if (state.error != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: ViraSpacing.sm),
            child: Text(
              state.error!,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.error,
              ),
            ),
          ),
        Expanded(
          child: state.loading
              ? const Center(child: CircularProgressIndicator())
              : DefaultTabController(
                  length: 3,
                  child: Column(
                    children: [
                      const TabBar(
                        tabs: [
                          Tab(text: 'Files'),
                          Tab(text: 'Terminal'),
                          Tab(text: 'Snapshots'),
                        ],
                      ),
                      Expanded(
                        child: TabBarView(
                          children: [
                            const FileBrowser(),
                            const TerminalPanel(),
                            const SnapshotPanel(),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
        ),
      ],
    );
  }
}
