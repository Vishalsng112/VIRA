import 'package:shared_preferences/shared_preferences.dart';

class DraftStore {
  DraftStore(this._preferences);

  final Future<SharedPreferences> _preferences;

  String _key(String conversationId) => 'vira.draft.$conversationId';

  String _usedKey(String conversationId) => 'vira.draft.$conversationId.used';

  Future<String> read(String conversationId) async {
    final preferences = await _preferences;
    return preferences.getString(_key(conversationId)) ?? '';
  }

  Future<void> write(
    String conversationId,
    String value, {
    DateTime? at,
  }) async {
    final preferences = await _preferences;
    if (value.trim().isEmpty) {
      await clear(conversationId);
      return;
    }
    await preferences.setString(_key(conversationId), value);
    await preferences.setInt(
      _usedKey(conversationId),
      (at ?? DateTime.now()).millisecondsSinceEpoch,
    );
  }

  Future<void> clear(String conversationId) async {
    final preferences = await _preferences;
    await preferences.remove(_key(conversationId));
    await preferences.remove(_usedKey(conversationId));
  }

  Future<int> enforceLimit(int maxEntries) async {
    final preferences = await _preferences;
    final entries = <(String, int)>[];
    for (final key in preferences.getKeys()) {
      if (!key.startsWith('vira.draft.') || !key.endsWith('.used')) {
        continue;
      }
      final conversationId = key.substring(
        'vira.draft.'.length,
        key.length - '.used'.length,
      );
      final used = preferences.getInt(key) ?? 0;
      entries.add((conversationId, used));
    }
    if (entries.length <= maxEntries) {
      return 0;
    }
    entries.sort((left, right) => left.$2.compareTo(right.$2));
    final remove = entries.length - maxEntries;
    for (var index = 0; index < remove; index += 1) {
      await clear(entries[index].$1);
    }
    return remove;
  }
}
