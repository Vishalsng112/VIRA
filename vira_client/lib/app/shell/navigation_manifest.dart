import 'package:flutter/material.dart';

import '../../generated/api/api.dart';

class AppModule {
  const AppModule({
    required this.id,
    required this.label,
    required this.path,
    required this.icon,
    required this.selectedIcon,
    this.capability,
    this.adminOnly = false,
  });

  final String id;
  final String label;
  final String path;
  final IconData icon;
  final IconData selectedIcon;
  final String? capability;
  final bool adminOnly;
}

const appModules = <AppModule>[
  AppModule(
    id: 'chat',
    label: 'Chat',
    path: '/chat',
    icon: Icons.forum_outlined,
    selectedIcon: Icons.forum,
    capability: 'chat',
  ),
  AppModule(
    id: 'workspaces',
    label: 'Workspaces',
    path: '/workspaces',
    icon: Icons.workspaces_outlined,
    selectedIcon: Icons.workspaces,
    capability: 'dev_environment',
  ),
  AppModule(
    id: 'knowledge',
    label: 'Knowledge',
    path: '/knowledge',
    icon: Icons.library_books_outlined,
    selectedIcon: Icons.library_books,
    capability: 'knowledge',
  ),
  AppModule(
    id: 'devices',
    label: 'Devices',
    path: '/devices',
    icon: Icons.devices_outlined,
    selectedIcon: Icons.devices,
    capability: 'devices',
  ),
  AppModule(
    id: 'notifications',
    label: 'Inbox',
    path: '/notifications',
    icon: Icons.inbox_outlined,
    selectedIcon: Icons.inbox,
    capability: 'notifications',
  ),
  AppModule(
    id: 'settings',
    label: 'Settings',
    path: '/settings',
    icon: Icons.settings_outlined,
    selectedIcon: Icons.settings,
  ),
  AppModule(
    id: 'admin',
    label: 'Admin',
    path: '/admin',
    icon: Icons.admin_panel_settings_outlined,
    selectedIcon: Icons.admin_panel_settings,
    capability: 'admin',
    adminOnly: true,
  ),
];

List<AppModule> visibleModules(
  Capabilities? capabilities, {
  bool isAdmin = false,
}) {
  return appModules
      .where(
        (module) =>
            (capabilities == null ||
                _enabled(capabilities, module.capability)) &&
            (!module.adminOnly || isAdmin),
      )
      .toList();
}

bool _enabled(Capabilities capabilities, String? capability) {
  return switch (capability) {
    null => true,
    'chat' => capabilities.chat ?? true,
    'dev_environment' => capabilities.devEnvironment ?? true,
    'knowledge' => capabilities.knowledge ?? true,
    'devices' => capabilities.devices ?? true,
    _ => true,
  };
}

int moduleIndexFor(String location, List<AppModule> modules) {
  final index = modules.indexWhere(
    (module) => location.startsWith(module.path),
  );
  return index < 0 ? 0 : index;
}
