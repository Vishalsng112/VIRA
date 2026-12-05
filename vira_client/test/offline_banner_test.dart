import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/core/connectivity/connectivity_banner.dart';
import 'package:vira_client/core/connectivity/connectivity_provider.dart';
import 'package:vira_client/core/design/theme.dart';

void main() {
  testWidgets('offline banner announces cached content', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          connectivityProvider.overrideWith((ref) => Stream.value(false)),
        ],
        child: MaterialApp(
          theme: buildLightTheme(),
          home: const Scaffold(body: ConnectivityBanner(child: SizedBox())),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Offline. Showing cached content.'), findsOneWidget);
  });

  testWidgets('online state hides the banner', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          connectivityProvider.overrideWith((ref) => Stream.value(true)),
        ],
        child: MaterialApp(
          theme: buildLightTheme(),
          home: const Scaffold(body: ConnectivityBanner(child: SizedBox())),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Offline. Showing cached content.'), findsNothing);
  });
}
