import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/design/tokens/spacing.dart';
import '../../../generated/api/api.dart';
import '../application/workspaces_controller.dart';

class WorkspacesPage extends ConsumerWidget {
  const WorkspacesPage({super.key});

  Future<void> _create(BuildContext context, WidgetRef ref) async {
    final controller = TextEditingController();
    final name = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('New workspace'),
        content: TextField(
          controller: controller,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'Name'),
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
    if (name == null || name.trim().isEmpty) {
      return;
    }
    final workspace = await ref
        .read(workspacesProvider.notifier)
        .create(name.trim());
    if (context.mounted) {
      context.go('/workspaces/${workspace.workspaceId}');
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final workspaces = ref.watch(workspacesProvider);
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Text('Workspaces', style: theme.textTheme.headlineMedium),
              const Spacer(),
              FilledButton.icon(
                onPressed: () => _create(context, ref),
                icon: const Icon(Icons.add),
                label: const Text('New workspace'),
              ),
            ],
          ),
        ),
        Expanded(
          child: workspaces.when(
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (error, stack) => Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    'Could not load workspaces',
                    style: theme.textTheme.titleMedium,
                  ),
                  const SizedBox(height: ViraSpacing.xs),
                  Text(error.toString(), style: theme.textTheme.bodySmall),
                  const SizedBox(height: ViraSpacing.sm),
                  OutlinedButton(
                    onPressed: () =>
                        ref.read(workspacesProvider.notifier).refresh(),
                    child: const Text('Retry'),
                  ),
                ],
              ),
            ),
            data: (page) => page.items.isEmpty
                ? Center(
                    child: Text(
                      'No workspaces yet.',
                      style: theme.textTheme.bodyMedium,
                    ),
                  )
                : ListView.builder(
                    padding: const EdgeInsets.symmetric(
                      horizontal: ViraSpacing.sm,
                    ),
                    itemCount: page.items.length + (page.hasMore ? 1 : 0),
                    itemBuilder: (context, index) {
                      if (index >= page.items.length) {
                        return TextButton(
                          onPressed: () =>
                              ref.read(workspacesProvider.notifier).loadMore(),
                          child: const Text('Load more'),
                        );
                      }
                      return _WorkspaceCard(workspace: page.items[index]);
                    },
                  ),
          ),
        ),
      ],
    );
  }
}

class _WorkspaceCard extends ConsumerWidget {
  const _WorkspaceCard({required this.workspace});

  final WorkspaceSummary workspace;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final environment = workspace.environment.state ?? 'stopped';
    final running = environment == 'running';
    return Card(
      margin: const EdgeInsets.only(bottom: ViraSpacing.sm),
      child: ListTile(
        contentPadding: const EdgeInsets.all(ViraSpacing.sm),
        leading: Icon(
          Icons.workspaces_outlined,
          color: theme.colorScheme.primary,
        ),
        title: Text(workspace.name, style: theme.textTheme.titleMedium),
        subtitle: Text(
          '${workspace.usage.files ?? 0} files · '
          '${_bytes(workspace.usage.bytes ?? 0)} · $environment',
          style: theme.textTheme.bodySmall,
        ),
        trailing: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Chip(
              label: Text(running ? 'running' : 'stopped'),
              visualDensity: VisualDensity.compact,
            ),
            IconButton(
              tooltip: 'Delete workspace',
              icon: const Icon(Icons.delete_outline),
              onPressed: () async {
                final confirmed = await showDialog<bool>(
                  context: context,
                  builder: (context) => AlertDialog(
                    title: const Text('Delete workspace?'),
                    content: Text(
                      '${workspace.name} and its files will be removed.',
                    ),
                    actions: [
                      TextButton(
                        onPressed: () => Navigator.of(context).pop(false),
                        child: const Text('Cancel'),
                      ),
                      FilledButton(
                        onPressed: () => Navigator.of(context).pop(true),
                        child: const Text('Delete'),
                      ),
                    ],
                  ),
                );
                if (confirmed == true) {
                  await ref
                      .read(workspacesProvider.notifier)
                      .remove(workspace.workspaceId);
                }
              },
            ),
          ],
        ),
        onTap: () => context.go('/workspaces/${workspace.workspaceId}'),
      ),
    );
  }

  String _bytes(int value) {
    if (value < 1024) {
      return '$value B';
    }
    if (value < 1024 * 1024) {
      return '${(value / 1024).toStringAsFixed(1)} KB';
    }
    return '${(value / (1024 * 1024)).toStringAsFixed(1)} MB';
  }
}
