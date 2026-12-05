import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vira_client/features/chat/data/draft_store.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('draft cache evicts the least recently used entries', () async {
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    final store = DraftStore(Future.value(preferences));
    for (var index = 0; index < 5; index += 1) {
      await store.write(
        'conversation-$index',
        'draft $index',
        at: DateTime(2026, 12, 5, 10, index),
      );
    }
    final removed = await store.enforceLimit(3);
    expect(removed, 2);
    expect(await store.read('conversation-0'), '');
    expect(await store.read('conversation-1'), '');
    expect(await store.read('conversation-2'), 'draft 2');
    expect(await store.read('conversation-4'), 'draft 4');
    expect(
      preferences
          .getKeys()
          .where((key) => key.startsWith('vira.draft.'))
          .length,
      6,
    );
  });

  test('clearing a draft removes content and access time', () async {
    SharedPreferences.setMockInitialValues({});
    final preferences = await SharedPreferences.getInstance();
    final store = DraftStore(Future.value(preferences));
    await store.write('conversation-1', 'draft');
    await store.clear('conversation-1');
    expect(await store.read('conversation-1'), '');
    expect(
      preferences.getKeys().where((key) => key.startsWith('vira.draft.')),
      isEmpty,
    );
  });
}
