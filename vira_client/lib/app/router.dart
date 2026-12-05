import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../features/account/account.dart';
import '../features/auth/auth.dart';
import '../features/chat/chat.dart';
import '../features/devices/devices.dart';
import '../features/knowledge/knowledge.dart';
import '../features/notifications/notifications.dart';
import '../features/workspaces/workspaces.dart';
import 'shell/app_shell.dart';
import 'shell/navigation_manifest.dart';

final routerProvider = Provider<GoRouter>((ref) {
  final session = ref.watch(sessionProvider);
  final bootstrap = ref.watch(bootstrapProvider);
  final modules = visibleModules(
    bootstrap.valueOrNull?.capabilities,
    isAdmin: session.user?.roles.contains('admin') ?? false,
  );
  return GoRouter(
    initialLocation: '/chat',
    redirect: (context, state) {
      final location = state.uri.path;
      if (session.loading) {
        return location == '/splash' ? null : '/splash';
      }
      if (!session.isAuthenticated) {
        return location == '/login' ? null : '/login';
      }
      if (location == '/login' || location == '/splash') {
        return modules.first.path;
      }
      final allowed = modules.any((module) => location.startsWith(module.path));
      return allowed ? null : modules.first.path;
    },
    routes: [
      GoRoute(path: '/splash', builder: (context, state) => const SplashPage()),
      GoRoute(path: '/login', builder: (context, state) => const LoginPage()),
      ShellRoute(
        builder: (context, state, child) =>
            AppShell(location: state.uri.path, modules: modules, child: child),
        routes: [
          GoRoute(path: '/chat', builder: (context, state) => const ChatPage()),
          GoRoute(
            path: '/workspaces',
            builder: (context, state) => const WorkspacesPage(),
            routes: [
              GoRoute(
                path: ':workspaceId',
                builder: (context, state) => WorkspaceDetailPage(
                  workspaceId: state.pathParameters['workspaceId']!,
                ),
              ),
            ],
          ),
          GoRoute(
            path: '/knowledge',
            builder: (context, state) => const KnowledgePage(),
          ),
          GoRoute(
            path: '/devices',
            builder: (context, state) => const DevicesPage(),
            routes: [
              GoRoute(
                path: ':deviceId',
                builder: (context, state) => DeviceDetailPage(
                  deviceId: state.pathParameters['deviceId']!,
                ),
              ),
            ],
          ),
          GoRoute(
            path: '/notifications',
            builder: (context, state) => const NotificationsPage(),
          ),
          GoRoute(
            path: '/settings',
            builder: (context, state) => const SettingsPage(),
          ),
          GoRoute(
            path: '/admin',
            builder: (context, state) => const AdminPage(),
          ),
        ],
      ),
    ],
  );
});
