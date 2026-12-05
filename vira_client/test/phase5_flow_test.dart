import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/app/shell/navigation_manifest.dart';
import 'package:vira_client/core/routing/deep_link.dart';
import 'package:vira_client/features/account/application/account_controller.dart';
import 'package:vira_client/features/account/application/admin_controller.dart';
import 'package:vira_client/features/account/domain/account_repository.dart';
import 'package:vira_client/features/account/domain/admin_repository.dart';
import 'package:vira_client/features/notifications/application/notifications_controller.dart';
import 'package:vira_client/features/notifications/domain/notification_repository.dart';
import 'package:vira_client/generated/api/api.dart';

class FakeNotificationRepository implements NotificationRepository {
  bool marked = false;

  @override
  Future<PageNotification> notifications({String? cursor}) async {
    return PageNotification(
      items: [
        Notification(
          notificationId: 'notif-1',
          userId: 1,
          title: 'Run finished',
          body: 'Open vira://chat/conversation-1/run-1',
          read: marked,
        ),
      ],
    );
  }

  @override
  Future<void> markRead(String notificationId) async {
    marked = true;
  }

  @override
  Future<PageInboxMessage> inbox({String? cursor}) async {
    return const PageInboxMessage(
      items: [
        InboxMessage(
          messageId: 'inbox-1',
          content: 'Daily summary ready',
          senderId: 'agent',
        ),
      ],
    );
  }
}

class FakeAccountRepository implements AccountRepository {
  bool passwordChanged = false;
  bool sessionsRevoked = false;

  @override
  Future<AccountSummary> account() async {
    return const AccountSummary(
      serverVersion: '0.8.0-alpha.1',
      user: AppUser(
        userId: 1,
        publicId: 'public',
        username: 'admin',
        roles: ['admin'],
      ),
    );
  }

  @override
  Future<void> changePassword(String current, String next) async {
    passwordChanged = true;
  }

  @override
  Future<void> revokeAllSessions() async {
    sessionsRevoked = true;
  }

  @override
  Future<Map<String, dynamic>> export() async {
    return {
      'identity': {'username': 'admin'},
    };
  }

  @override
  Future<void> deleteAccount() async {}
}

class FakeAdminRepository implements AdminRepository {
  @override
  Future<PageUser> users({String? cursor}) async {
    return const PageUser(
      items: [
        User(
          userId: 1,
          publicId: 'public',
          username: 'admin',
          role: 'admin',
          status: 'active',
        ),
      ],
    );
  }

  @override
  Future<User> createUser({
    required String username,
    required String password,
    String role = 'user',
  }) async {
    return User(
      userId: 2,
      publicId: 'new',
      username: username,
      role: role,
      status: 'active',
    );
  }

  @override
  Future<User> updateUser(
    String publicId, {
    String? role,
    String? status,
  }) async {
    return User(
      userId: 1,
      publicId: publicId,
      username: 'admin',
      role: role ?? 'admin',
      status: status ?? 'active',
    );
  }

  @override
  Future<void> deleteUser(String publicId) async {}

  @override
  Future<PageOrganization> organizations({String? cursor}) async {
    return const PageOrganization(items: []);
  }

  @override
  Future<PageAuditEntry> audit({String? cursor}) async {
    return const PageAuditEntry(items: []);
  }

  @override
  Future<Map<String, dynamic>> operationsHealth() async {
    return {'state': 'healthy'};
  }

  @override
  Future<PageJob> jobs({String? cursor}) async {
    return const PageJob(items: []);
  }

  @override
  Future<Map<String, dynamic>> knowledgeHealth() async {
    return {'items': 2};
  }

  @override
  Future<List<Map<String, dynamic>>> knowledgeEvaluations() async {
    return const [];
  }

  @override
  Future<Map<String, dynamic>> reindex() async {
    return {'documents': 1};
  }
}

void main() {
  test('deep links parse to exact routes', () {
    final chat = DeepLinkParser.parse('vira://chat/conversation-1/run-1');
    expect(chat, isA<ChatDeepLink>());
    expect(chat?.route, '/chat');
    final device = DeepLinkParser.parse('vira://device/device-1');
    expect(device?.route, '/devices/device-1');
    final workspace = DeepLinkParser.parse('vira://workspace/ws-1');
    expect(workspace?.route, '/workspaces/ws-1');
    expect(DeepLinkParser.parse('https://example.com'), isNull);
    expect(
      DeepLinkParser.extract('Open vira://device/device-2 for details')?.route,
      '/devices/device-2',
    );
  });

  test('admin module requires both capability and role', () {
    const capabilities = Capabilities(admin: true);
    final member = visibleModules(capabilities);
    final admin = visibleModules(capabilities, isAdmin: true);
    expect(member.any((module) => module.id == 'admin'), false);
    expect(admin.any((module) => module.id == 'admin'), true);
  });

  test('notifications load, unread count and mark read', () async {
    final repository = FakeNotificationRepository();
    final container = ProviderContainer(
      overrides: [notificationRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(
      notificationsProvider,
      (previous, next) {},
    );
    addTearDown(subscription.close);
    for (var index = 0; index < 100; index += 1) {
      if (!container.read(notificationsProvider).loading) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    final state = container.read(notificationsProvider);
    expect(state.notifications.length, 1);
    expect(state.inbox.length, 1);
    expect(state.unread, 1);
    await container
        .read(notificationsProvider.notifier)
        .markRead(state.notifications.first);
    expect(container.read(notificationsProvider).unread, 0);
    expect(repository.marked, true);
  });

  test('account loads and changes password', () async {
    final repository = FakeAccountRepository();
    final container = ProviderContainer(
      overrides: [accountRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(accountProvider, (previous, next) {});
    addTearDown(subscription.close);
    for (var index = 0; index < 100; index += 1) {
      if (!container.read(accountProvider).loading) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    expect(container.read(accountProvider).account?.user.username, 'admin');
    final changed = await container
        .read(accountProvider.notifier)
        .changePassword('old', 'new');
    expect(changed, true);
    expect(repository.passwordChanged, true);
    await container.read(accountProvider.notifier).revokeSessions();
    expect(repository.sessionsRevoked, true);
  });

  test('admin data loads when the admin surface is opened', () async {
    final repository = FakeAdminRepository();
    final container = ProviderContainer(
      overrides: [adminRepositoryProvider.overrideWithValue(repository)],
    );
    addTearDown(container.dispose);
    final subscription = container.listen(adminProvider, (previous, next) {});
    addTearDown(subscription.close);
    for (var index = 0; index < 100; index += 1) {
      if (container.read(adminProvider).hasValue) {
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    final admin = container.read(adminProvider).valueOrNull;
    expect(admin, isNotNull);
    expect(admin!.users.length, 1);
    expect(admin.operationsHealth['state'], 'healthy');
  });
}
