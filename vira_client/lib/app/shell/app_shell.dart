import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/connectivity/connectivity_banner.dart';
import '../../core/design/tokens/spacing.dart';
import 'navigation_manifest.dart';

class AppShell extends StatelessWidget {
  const AppShell({
    super.key,
    required this.location,
    required this.modules,
    required this.child,
  });

  final String location;
  final List<AppModule> modules;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final index = moduleIndexFor(location, modules);
    return LayoutBuilder(
      builder: (context, constraints) {
        final compact = constraints.maxWidth < 720;
        if (compact) {
          return Scaffold(
            body: SafeArea(child: ConnectivityBanner(child: child)),
            bottomNavigationBar: NavigationBar(
              selectedIndex: index,
              onDestinationSelected: (value) {
                context.go(modules[value].path);
              },
              destinations: [
                for (final module in modules)
                  NavigationDestination(
                    icon: Icon(module.icon),
                    selectedIcon: Icon(module.selectedIcon),
                    label: module.label,
                  ),
              ],
            ),
          );
        }
        return Scaffold(
          body: SafeArea(
            child: ConnectivityBanner(
              child: Row(
                children: [
                  NavigationRail(
                    selectedIndex: index,
                    labelType: NavigationRailLabelType.all,
                    onDestinationSelected: (value) {
                      context.go(modules[value].path);
                    },
                    destinations: [
                      for (final module in modules)
                        NavigationRailDestination(
                          icon: Icon(module.icon),
                          selectedIcon: Icon(module.selectedIcon),
                          label: Text(module.label),
                        ),
                    ],
                  ),
                  const VerticalDivider(width: 1),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.all(ViraSpacing.sm),
                      child: child,
                    ),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}
