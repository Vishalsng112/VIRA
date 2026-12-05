import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/config/app_config.dart';
import '../../../core/design/tokens/spacing.dart';
import '../../auth/auth.dart';
import '../application/account_controller.dart';
import '../application/preferences_controller.dart';
import 'admin_panel.dart';

class SettingsPage extends ConsumerWidget {
  const SettingsPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    final bootstrap = ref.watch(bootstrapProvider);
    final admin =
        (session.user?.roles.contains('admin') ?? false) &&
        (bootstrap.valueOrNull?.capabilities.admin ?? false);
    final theme = Theme.of(context);
    return DefaultTabController(
      length: admin ? 4 : 3,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(ViraSpacing.sm),
            child: Row(
              children: [
                Text('Settings', style: theme.textTheme.headlineMedium),
                const Spacer(),
                Text('v$appVersion', style: theme.textTheme.labelSmall),
              ],
            ),
          ),
          TabBar(
            isScrollable: true,
            tabs: [
              const Tab(text: 'Account'),
              const Tab(text: 'Notifications'),
              const Tab(text: 'Privacy'),
              if (admin) const Tab(text: 'Admin'),
            ],
          ),
          Expanded(
            child: TabBarView(
              children: [
                const _AccountTab(),
                const _NotificationsTab(),
                const _PrivacyTab(),
                if (admin) const AdminPanel(),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _AccountTab extends ConsumerWidget {
  const _AccountTab();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(accountProvider);
    final session = ref.watch(sessionProvider);
    final theme = Theme.of(context);
    return ListView(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      children: [
        Card(
          child: ListTile(
            leading: const Icon(Icons.person_outline),
            title: Text(
              state.account?.user.username ?? session.user?.username ?? '',
            ),
            subtitle: Text(
              'roles: ${(state.account?.user.roles ?? session.user?.roles ?? []).join(', ')}',
            ),
          ),
        ),
        Card(
          child: ListTile(
            leading: const Icon(Icons.dns_outlined),
            title: const Text('Server'),
            subtitle: Text(
              'protocol v$protocolVersion · '
              'server ${state.account?.serverVersion ?? 'unknown'}',
            ),
          ),
        ),
        const SizedBox(height: ViraSpacing.sm),
        OutlinedButton(
          onPressed: () => _changePassword(context, ref),
          child: const Text('Change password'),
        ),
        const SizedBox(height: ViraSpacing.xs),
        OutlinedButton(
          onPressed: () => _revokeSessions(context, ref),
          child: const Text('Sign out all sessions'),
        ),
        const SizedBox(height: ViraSpacing.xs),
        OutlinedButton(
          onPressed: () => _export(context, ref),
          child: const Text('Export account data'),
        ),
        const SizedBox(height: ViraSpacing.xs),
        OutlinedButton(
          onPressed: () => _deleteAccount(context, ref),
          child: Text(
            'Delete account',
            style: TextStyle(color: theme.colorScheme.error),
          ),
        ),
        const SizedBox(height: ViraSpacing.lg),
        FilledButton.tonal(
          onPressed: () => ref.read(sessionProvider.notifier).logout(),
          child: const Text('Sign out'),
        ),
        if (state.error != null) ...[
          const SizedBox(height: ViraSpacing.sm),
          Text(
            state.error!,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
        ],
      ],
    );
  }

  Future<void> _changePassword(BuildContext context, WidgetRef ref) async {
    final current = TextEditingController();
    final next = TextEditingController();
    final result = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Change password'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: current,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Current password'),
            ),
            const SizedBox(height: ViraSpacing.xs),
            TextField(
              controller: next,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'New password'),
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
            child: const Text('Change'),
          ),
        ],
      ),
    );
    if (result == true) {
      final changed = await ref
          .read(accountProvider.notifier)
          .changePassword(current.text, next.text);
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(changed ? 'Password changed.' : 'Change failed.'),
          ),
        );
      }
    }
    current.dispose();
    next.dispose();
  }

  Future<void> _revokeSessions(BuildContext context, WidgetRef ref) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Sign out all sessions?'),
        content: const Text('Every device is signed out, including this one.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Sign out all'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await ref.read(accountProvider.notifier).revokeSessions();
      await ref.read(sessionProvider.notifier).logout();
    }
  }

  Future<void> _export(BuildContext context, WidgetRef ref) async {
    final data = await ref.read(accountProvider.notifier).export();
    if (!context.mounted || data == null) {
      return;
    }
    final text = const JsonEncoder.withIndent('  ').convert(data);
    await showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Account export'),
        content: SizedBox(
          width: 520,
          child: SingleChildScrollView(
            child: SelectableText(
              text.length > 20000 ? '${text.substring(0, 20000)}\n...' : text,
              style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  Future<void> _deleteAccount(BuildContext context, WidgetRef ref) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete account?'),
        content: const Text(
          'This removes the account, conversations, knowledge, devices and '
          'workspaces. It cannot be undone.',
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
      final deleted = await ref.read(accountProvider.notifier).deleteAccount();
      if (deleted) {
        await ref.read(sessionProvider.notifier).logout();
      }
    }
  }
}

class _NotificationsTab extends ConsumerWidget {
  const _NotificationsTab();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final preferences = ref.watch(preferencesProvider);
    final controller = ref.read(preferencesProvider.notifier);
    return ListView(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      children: [
        SwitchListTile(
          title: const Text('Notifications'),
          subtitle: const Text('Master switch for all alerts.'),
          value: preferences.notificationsEnabled,
          onChanged: controller.setNotifications,
        ),
        SwitchListTile(
          title: const Text('Agent results'),
          value: preferences.agentResults,
          onChanged: controller.setAgentResults,
        ),
        SwitchListTile(
          title: const Text('Approvals'),
          value: preferences.approvals,
          onChanged: controller.setApprovals,
        ),
        SwitchListTile(
          title: const Text('Device alerts'),
          value: preferences.deviceAlerts,
          onChanged: controller.setDeviceAlerts,
        ),
        SwitchListTile(
          title: const Text('Knowledge updates'),
          value: preferences.knowledgeUpdates,
          onChanged: controller.setKnowledgeUpdates,
        ),
      ],
    );
  }
}

class _PrivacyTab extends ConsumerWidget {
  const _PrivacyTab();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final preferences = ref.watch(preferencesProvider);
    final controller = ref.read(preferencesProvider.notifier);
    final theme = Theme.of(context);
    return ListView(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(ViraSpacing.sm),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'What is stored locally',
                  style: theme.textTheme.titleMedium,
                ),
                const SizedBox(height: ViraSpacing.xs),
                const Text(
                  'The session token is stored in platform secure storage. '
                  'Conversations, drafts and device credentials are cached '
                  'locally. Nothing is uploaded automatically.',
                ),
              ],
            ),
          ),
        ),
        SwitchListTile(
          title: const Text('Local diagnostics'),
          subtitle: const Text(
            'Record redacted request metadata. Never tokens or content.',
          ),
          value: preferences.diagnosticsEnabled,
          onChanged: controller.setDiagnostics,
        ),
        const SizedBox(height: ViraSpacing.xs),
        OutlinedButton(
          onPressed: () async {
            await controller.clearCache();
            if (context.mounted) {
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(content: Text('Local drafts cleared.')),
              );
            }
          },
          child: const Text('Clear local drafts'),
        ),
      ],
    );
  }
}
