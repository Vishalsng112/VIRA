import 'package:flutter/material.dart' hide Notification;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/design/tokens/spacing.dart';
import '../../../core/routing/deep_link.dart';
import '../../../generated/api/api.dart';
import '../application/notifications_controller.dart';

class NotificationsPage extends ConsumerWidget {
  const NotificationsPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(notificationsProvider);
    final theme = Theme.of(context);
    return DefaultTabController(
      length: 2,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(ViraSpacing.sm),
            child: Row(
              children: [
                Text('Inbox', style: theme.textTheme.headlineMedium),
                const SizedBox(width: ViraSpacing.xs),
                if (state.unread > 0)
                  Chip(
                    label: Text('${state.unread} unread'),
                    visualDensity: VisualDensity.compact,
                  ),
                const Spacer(),
                IconButton(
                  onPressed: () =>
                      ref.read(notificationsProvider.notifier).load(),
                  icon: const Icon(Icons.refresh),
                  tooltip: 'Refresh',
                ),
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
          const TabBar(
            tabs: [
              Tab(text: 'Notifications'),
              Tab(text: 'Agent inbox'),
            ],
          ),
          Expanded(
            child: state.loading
                ? const Center(child: CircularProgressIndicator())
                : TabBarView(
                    children: [
                      _NotificationList(notifications: state.notifications),
                      _InboxList(messages: state.inbox),
                    ],
                  ),
          ),
        ],
      ),
    );
  }
}

class _NotificationList extends ConsumerWidget {
  const _NotificationList({required this.notifications});

  final List<Notification> notifications;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    if (notifications.isEmpty) {
      return Center(
        child: Text('No notifications.', style: theme.textTheme.bodySmall),
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      itemCount: notifications.length,
      itemBuilder: (context, index) {
        final notification = notifications[index];
        final link = DeepLinkParser.extract(
          '${notification.title} ${notification.body}',
        );
        final unread = notification.read != true;
        return Card(
          margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
          child: ListTile(
            leading: Icon(
              link == null ? Icons.notifications_outlined : deepLinkIcon(link),
              color: unread ? theme.colorScheme.primary : null,
            ),
            title: Text(
              notification.title,
              style: unread
                  ? theme.textTheme.titleMedium
                  : theme.textTheme.bodyLarge,
            ),
            subtitle: Text(notification.body),
            trailing: unread
                ? Icon(Icons.circle, size: 8, color: theme.colorScheme.primary)
                : null,
            onTap: () async {
              await ref
                  .read(notificationsProvider.notifier)
                  .markRead(notification);
              if (link != null && context.mounted) {
                context.go(link.route);
              }
            },
          ),
        );
      },
    );
  }
}

class _InboxList extends StatelessWidget {
  const _InboxList({required this.messages});

  final List<InboxMessage> messages;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (messages.isEmpty) {
      return Center(
        child: Text('No agent messages.', style: theme.textTheme.bodySmall),
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      itemCount: messages.length,
      itemBuilder: (context, index) {
        final message = messages[index];
        return Card(
          margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
          child: ListTile(
            leading: const Icon(Icons.smart_toy_outlined),
            title: Text(message.content),
            subtitle: Text(
              'from ${message.senderId ?? 'agent'} · '
              '${message.createdAt ?? ''}',
            ),
          ),
        );
      },
    );
  }
}
