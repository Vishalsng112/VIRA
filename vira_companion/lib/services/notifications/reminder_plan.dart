import 'package:flutter/foundation.dart';

import '../../core/models/agent_inbox.dart';

/// A local reminder derived from a server schedule.
class ReminderPlan {
  const ReminderPlan({
    required this.key,
    required this.scheduleId,
    required this.title,
    required this.body,
    required this.when,
  });

  final String key;
  final String scheduleId;
  final String title;
  final String body;
  final DateTime when;
}

/// Five minutes before the server's next run is enough to be useful without
/// competing with the result notification that follows the run.
const reminderLead = Duration(minutes: 5);

ReminderPlan? planForSchedule(
  AgentSchedule schedule, {
  DateTime? now,
  Duration lead = reminderLead,
}) {
  if (!schedule.enabled) return null;
  final nextRun = schedule.nextRunAt;
  if (nextRun == null) return null;
  final when = nextRun.toUtc().subtract(lead);
  if (!when.isAfter((now ?? DateTime.now()).toUtc())) return null;
  final name = schedule.name.trim().isEmpty ? 'Scheduled agent' : schedule.name.trim();
  final message = schedule.message.trim();
  return ReminderPlan(
    key: 'schedule:${schedule.id}',
    scheduleId: schedule.id,
    title: 'Scheduled: $name',
    body: message.isEmpty ? 'Your scheduled agent is about to run.' : message,
    when: when,
  );
}

/// `system` means the OS keeps the reminder after the app closes.
/// `foreground` means VIRA Companion must stay running (Linux today).
/// `unavailable` means the platform cannot surface notifications.
String schedulingModeFor(TargetPlatform platform, {bool web = kIsWeb}) {
  if (web) return 'foreground';
  switch (platform) {
    case TargetPlatform.android:
    case TargetPlatform.iOS:
    case TargetPlatform.macOS:
    case TargetPlatform.windows:
      return 'system';
    case TargetPlatform.linux:
      return 'foreground';
    case TargetPlatform.fuchsia:
      return 'unavailable';
  }
}
