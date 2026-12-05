import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/tokens/spacing.dart';
import '../../../generated/api/api.dart';
import '../application/workspace_controller.dart';

class SnapshotPanel extends ConsumerWidget {
  const SnapshotPanel({super.key});

  Future<void> _create(BuildContext context, WidgetRef ref) async {
    final controller = TextEditingController();
    final label = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Create snapshot'),
        content: TextField(
          controller: controller,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'Label'),
          onSubmitted: (value) => Navigator.of(context).pop(value),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(controller.text),
            child: const Text('Create'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (label == null) {
      return;
    }
    await ref.read(workspaceProvider.notifier).createSnapshot(label.trim());
  }

  Future<void> _restore(
    BuildContext context,
    WidgetRef ref,
    WorkspaceSnapshot snapshot,
  ) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Restore snapshot?'),
        content: Text(
          'Files changed after "${snapshot.label ?? 'snapshot'}" will be overwritten. '
          'A pre-restore snapshot is created first.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Restore'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await ref
          .read(workspaceProvider.notifier)
          .restoreSnapshot(snapshot.snapshotId);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(workspaceProvider);
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Text('Snapshots', style: theme.textTheme.titleMedium),
              const Spacer(),
              FilledButton.icon(
                onPressed: () => _create(context, ref),
                icon: const Icon(Icons.camera_alt_outlined),
                label: const Text('Snapshot'),
              ),
            ],
          ),
        ),
        Expanded(
          child: state.snapshots.isEmpty
              ? Center(
                  child: Text(
                    'No snapshots yet.',
                    style: theme.textTheme.bodySmall,
                  ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.symmetric(
                    horizontal: ViraSpacing.sm,
                  ),
                  itemCount: state.snapshots.length,
                  itemBuilder: (context, index) {
                    final snapshot = state.snapshots[index];
                    return Card(
                      child: ListTile(
                        leading: const Icon(Icons.history),
                        title: Text(snapshot.label ?? 'snapshot'),
                        subtitle: Text(snapshot.createdAt ?? ''),
                        trailing: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            TextButton(
                              onPressed: () => _restore(context, ref, snapshot),
                              child: const Text('Restore'),
                            ),
                            IconButton(
                              tooltip: 'Delete snapshot',
                              icon: const Icon(Icons.delete_outline),
                              onPressed: () => ref
                                  .read(workspaceProvider.notifier)
                                  .deleteSnapshot(snapshot.snapshotId),
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }
}
