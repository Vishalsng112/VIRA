import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/tokens/spacing.dart';
import '../application/admin_controller.dart';

class AdminPanel extends ConsumerWidget {
  const AdminPanel({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(adminProvider);
    final theme = Theme.of(context);
    return state.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (error, stack) => Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              'Could not load admin data',
              style: theme.textTheme.titleMedium,
            ),
            const SizedBox(height: ViraSpacing.xs),
            Text(error.toString(), style: theme.textTheme.bodySmall),
            const SizedBox(height: ViraSpacing.sm),
            OutlinedButton(
              onPressed: () => ref.read(adminProvider.notifier).refresh(),
              child: const Text('Retry'),
            ),
          ],
        ),
      ),
      data: (data) => ListView(
        padding: const EdgeInsets.all(ViraSpacing.sm),
        children: [
          _UsersSection(data: data),
          _Section(
            title: 'Organizations',
            children: [
              for (final organization in data.organizations)
                ListTile(
                  dense: true,
                  title: Text(organization.name),
                  subtitle: Text(organization.slug),
                ),
            ],
          ),
          _Section(
            title: 'Operations',
            children: [
              ListTile(
                dense: true,
                title: const Text('Health'),
                subtitle: Text(_json(data.operationsHealth)),
              ),
              for (final job in data.jobs)
                ListTile(
                  dense: true,
                  title: Text(job.type),
                  subtitle: Text(job.status ?? ''),
                ),
            ],
          ),
          _Section(
            title: 'Knowledge',
            children: [
              ListTile(
                dense: true,
                title: const Text('Retrieval health'),
                subtitle: Text(_json(data.knowledgeHealth)),
              ),
              ListTile(
                dense: true,
                title: const Text('Evaluations'),
                subtitle: Text('${data.evaluations.length} recorded'),
              ),
              Padding(
                padding: const EdgeInsets.all(ViraSpacing.xs),
                child: OutlinedButton(
                  onPressed: () => ref.read(adminProvider.notifier).reindex(),
                  child: const Text('Reindex documents'),
                ),
              ),
            ],
          ),
          _Section(
            title: 'Audit',
            children: [
              for (final entry in data.audit.take(20))
                ListTile(
                  dense: true,
                  title: Text(entry.eventType),
                  subtitle: Text(
                    '${entry.createdAt ?? ''} · user ${entry.userId ?? '-'}',
                  ),
                ),
            ],
          ),
        ],
      ),
    );
  }

  String _json(Map<String, dynamic> value) {
    final text = jsonEncode(value);
    return text.length > 400 ? '${text.substring(0, 400)}...' : text;
  }
}

class _Section extends StatelessWidget {
  const _Section({required this.title, required this.children});

  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
      child: ExpansionTile(title: Text(title), children: children),
    );
  }
}

class _UsersSection extends ConsumerWidget {
  const _UsersSection({required this.data});

  final AdminState data;

  Future<void> _create(BuildContext context, WidgetRef ref) async {
    final username = TextEditingController();
    final password = TextEditingController();
    var role = 'user';
    final result = await showDialog<bool>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: const Text('Create user'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: username,
                decoration: const InputDecoration(labelText: 'Username'),
              ),
              const SizedBox(height: ViraSpacing.xs),
              TextField(
                controller: password,
                obscureText: true,
                decoration: const InputDecoration(labelText: 'Password'),
              ),
              const SizedBox(height: ViraSpacing.xs),
              DropdownButtonFormField<String>(
                initialValue: role,
                decoration: const InputDecoration(labelText: 'Role'),
                items: const [
                  DropdownMenuItem(value: 'user', child: Text('user')),
                  DropdownMenuItem(value: 'admin', child: Text('admin')),
                ],
                onChanged: (value) =>
                    setDialogState(() => role = value ?? role),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Create'),
            ),
          ],
        ),
      ),
    );
    if (result == true) {
      await ref
          .read(adminProvider.notifier)
          .createUser(
            username: username.text.trim(),
            password: password.text,
            role: role,
          );
    }
    username.dispose();
    password.dispose();
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Card(
      margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
      child: ExpansionTile(
        title: Text('Users (${data.users.length})'),
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: ViraSpacing.sm),
            child: Align(
              alignment: Alignment.centerLeft,
              child: OutlinedButton(
                onPressed: () => _create(context, ref),
                child: const Text('Create user'),
              ),
            ),
          ),
          for (final user in data.users)
            ListTile(
              dense: true,
              title: Text(user.username),
              subtitle: Text('${user.role ?? 'user'} · ${user.status ?? ''}'),
              trailing: PopupMenuButton<String>(
                onSelected: (value) {
                  if (value == 'enable' || value == 'disable') {
                    ref
                        .read(adminProvider.notifier)
                        .setUserStatus(
                          user,
                          value == 'enable' ? 'active' : 'disabled',
                        );
                  }
                },
                itemBuilder: (context) => const [
                  PopupMenuItem(value: 'enable', child: Text('Enable')),
                  PopupMenuItem(value: 'disable', child: Text('Disable')),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
