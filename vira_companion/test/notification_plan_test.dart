import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vira_companion/core/models/agent_inbox.dart';
import 'package:vira_companion/services/notifications/reminder_plan.dart';

AgentSchedule _schedule({
  bool enabled = true,
  DateTime? nextRun,
  String name = 'Morning brief',
  String message = 'Review today',
}) {
  return AgentSchedule(
    id: 's1',
    agentId: 'morning-brief',
    name: name,
    message: message,
    scheduleType: 'daily',
    timezone: 'UTC',
    enabled: enabled,
    channels: const ['inapp'],
    input: const {},
    nextRunAt: nextRun ?? DateTime.utc(2026, 12, 3, 7, 30),
  );
}

void main() {
  group('reminder plans', () {
    test('schedules five minutes before the next run', () {
      final plan = planForSchedule(
        _schedule(),
        now: DateTime.utc(2026, 12, 2, 7),
      );
      expect(plan, isNotNull);
      expect(plan!.when, DateTime.utc(2026, 12, 3, 7, 25));
      expect(plan.key, 'schedule:s1');
      expect(plan.title, 'Scheduled: Morning brief');
      expect(plan.body, 'Review today');
    });

    test('disabled and past schedules produce no reminder', () {
      expect(
        planForSchedule(_schedule(enabled: false),
            now: DateTime.utc(2026, 12, 2)),
        isNull,
      );
      expect(
        planForSchedule(_schedule(),
            now: DateTime.utc(2026, 12, 3, 7, 30)),
        isNull,
      );
    });

    test('empty message gets an honest fallback', () {
      final plan = planForSchedule(
        _schedule(message: '   '),
        now: DateTime.utc(2026, 12, 2),
      );
      expect(plan!.body, 'Your scheduled agent is about to run.');
    });
  });

  group('scheduling capability', () {
    test('system platforms survive the app closing', () {
      for (final platform in [
        TargetPlatform.android,
        TargetPlatform.iOS,
        TargetPlatform.macOS,
        TargetPlatform.windows,
      ]) {
        expect(schedulingModeFor(platform), 'system');
      }
    });

    test('linux and web are honest about foreground-only delivery', () {
      expect(schedulingModeFor(TargetPlatform.linux), 'foreground');
      expect(schedulingModeFor(TargetPlatform.linux, web: true), 'foreground');
    });
  });
}
