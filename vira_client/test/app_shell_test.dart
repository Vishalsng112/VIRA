import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/app/shell/app_shell.dart';
import 'package:vira_client/app/shell/navigation_manifest.dart';
import 'package:vira_client/core/design/theme.dart';
import 'package:vira_client/features/chat/chat.dart';
import 'package:vira_client/generated/api/api.dart';

void main() {
  test('navigation manifest exposes the five primary modules', () {
    expect(appModules.length, 7);
    expect(appModules.map((module) => module.id), [
      'chat',
      'workspaces',
      'knowledge',
      'devices',
      'notifications',
      'settings',
      'admin',
    ]);
  });

  test('module index follows the location', () {
    expect(moduleIndexFor('/chat/123', appModules), 0);
    expect(moduleIndexFor('/workspaces', appModules), 1);
    expect(moduleIndexFor('/unknown', appModules), 0);
  });

  testWidgets('compact shell renders navigation and content', (tester) async {
    tester.view.physicalSize = const Size(500, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(
          theme: buildLightTheme(),
          home: const AppShell(
            location: '/chat',
            modules: appModules,
            child: ChatPage(),
          ),
        ),
      ),
    );
    expect(find.text('Chat'), findsWidgets);
    expect(find.text('Workspaces'), findsOneWidget);
    expect(find.text('Knowledge'), findsOneWidget);
  });

  test('capability flags hide unavailable modules', () {
    final modules = visibleModules(
      const Capabilities(
        chat: true,
        devEnvironment: false,
        knowledge: false,
        devices: false,
      ),
    );
    expect(modules.map((module) => module.id), [
      'chat',
      'notifications',
      'settings',
    ]);
  });
}
