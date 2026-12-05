import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vira_client/core/design/theme.dart';
import 'package:vira_client/features/auth/auth.dart';
import 'package:vira_client/features/chat/presentation/chat_composer.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('login page survives 200 percent text scale', (tester) async {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    tester.view.physicalSize = const Size(420, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ProviderScope(
        child: MediaQuery(
          data: const MediaQueryData(textScaler: TextScaler.linear(2)),
          child: MaterialApp(theme: buildLightTheme(), home: const LoginPage()),
        ),
      ),
    );
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(find.text('VIRA Client'), findsOneWidget);
  });

  testWidgets('composer send control has a semantic label', (tester) async {
    final controller = TextEditingController();
    addTearDown(controller.dispose);
    await tester.pumpWidget(
      MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: ChatComposer(
            controller: controller,
            onChanged: (value) {},
            onSend: () {},
            onCancel: () {},
            onRetry: () {},
            streaming: false,
            failed: false,
          ),
        ),
      ),
    );
    expect(find.bySemanticsLabel('Send message'), findsOneWidget);
  });
}
