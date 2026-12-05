import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/core/design/theme.dart';
import 'package:vira_client/features/auth/auth.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('login page renders locked form', (tester) async {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(theme: buildLightTheme(), home: const LoginPage()),
      ),
    );
    await tester.pump();
    expect(find.text('VIRA Client'), findsOneWidget);
    expect(find.text('Sign in'), findsOneWidget);
    expect(find.text('Username'), findsOneWidget);
    expect(find.text('Password'), findsOneWidget);
  });

  test('locked state has no authenticated user', () {
    const state = SessionState();
    expect(state.isLocked, true);
    expect(state.isAuthenticated, false);
  });
}
