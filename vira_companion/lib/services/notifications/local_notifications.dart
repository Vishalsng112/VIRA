import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import '../../core/models/agent_inbox.dart';
import 'reminder_plan.dart';

/// Thin wrapper around the platform notification plugin.
class LocalNotifications {
  LocalNotifications._();

  static final LocalNotifications instance = LocalNotifications._();

  final FlutterLocalNotificationsPlugin _plugin =
      FlutterLocalNotificationsPlugin();
  final Map<String, Timer> _timers = {};
  bool _ready = false;

  String get schedulingMode =>
      schedulingModeFor(defaultTargetPlatform, web: kIsWeb);

  Future<void> initialize({required Future<void> Function() onOpen}) async {
    if (_ready) return;
    tzdata.initializeTimeZones();
    const settings = InitializationSettings(
      android: AndroidInitializationSettings('@mipmap/ic_launcher'),
      iOS: DarwinInitializationSettings(),
      macOS: DarwinInitializationSettings(),
      linux: LinuxInitializationSettings(defaultActionName: 'Open VIRA'),
      windows: WindowsInitializationSettings(
        appName: 'VIRA Companion',
        appUserModelId: 'Vira.Link.AgentInbox',
        guid: 'd8e6f6b4-2a3c-4f1d-9d8e-6b1f2a7c3e5f',
      ),
      web: WebInitializationSettings(),
    );
    try {
      await _plugin.initialize(
        settings: settings,
        onDidReceiveNotificationResponse: (_) => onOpen(),
      );
      _ready = true;
    } on Object catch (error) {
      debugPrint('Native notifications unavailable: $error');
      _ready = false;
    }
  }

  Future<bool> requestPermission() async {
    if (!_ready) return false;
    try {
      if (kIsWeb) {
        final web = _plugin
            .resolvePlatformSpecificImplementation<
              WebFlutterLocalNotificationsPlugin
            >();
        return await web?.requestNotificationsPermission() ?? false;
      }
      switch (defaultTargetPlatform) {
        case TargetPlatform.android:
          final android = _plugin
              .resolvePlatformSpecificImplementation<
                AndroidFlutterLocalNotificationsPlugin
              >();
          return await android?.requestNotificationsPermission() ?? false;
        case TargetPlatform.iOS:
          final ios = _plugin
              .resolvePlatformSpecificImplementation<
                IOSFlutterLocalNotificationsPlugin
              >();
          return await ios?.requestPermissions(
                alert: true,
                badge: true,
                sound: true,
              ) ??
              false;
        case TargetPlatform.macOS:
          final macos = _plugin
              .resolvePlatformSpecificImplementation<
                MacOSFlutterLocalNotificationsPlugin
              >();
          return await macos?.requestPermissions(
                alert: true,
                badge: true,
                sound: true,
              ) ??
              false;
        default:
          return true;
      }
    } on Object catch (error) {
      debugPrint('Notification permission request failed: $error');
      return false;
    }
  }

  static const NotificationDetails _details = NotificationDetails(
    android: AndroidNotificationDetails(
      'vira_agent_updates',
      'Agent updates',
      channelDescription: 'Results from scheduled VIRA agents',
      importance: Importance.high,
      priority: Priority.high,
    ),
    iOS: DarwinNotificationDetails(),
    macOS: DarwinNotificationDetails(),
    linux: LinuxNotificationDetails(),
    windows: WindowsNotificationDetails(),
  );

  Future<void> show(AgentNotification notification) async {
    if (!_ready) return;
    try {
      await _plugin.show(
        id: notification.id.hashCode & 0x7fffffff,
        title: notification.title,
        body: notification.body,
        notificationDetails: _details,
        payload: 'inbox',
      );
    } on Object catch (error) {
      debugPrint('Could not show native notification: $error');
    }
  }

  /// Schedule a local reminder. Returns true when the reminder was accepted.
  ///
  /// Android, iOS, macOS and Windows use OS scheduling. Linux and web keep a
  /// process-local timer, so VIRA Companion must stay running there.
  Future<bool> schedule(ReminderPlan plan) async {
    if (!_ready) return false;
    final id = plan.key.hashCode & 0x7fffffff;
    await cancel(plan.key);

    if (schedulingMode == 'system') {
      try {
        await _plugin.zonedSchedule(
          id: id,
          title: plan.title,
          body: plan.body,
          scheduledDate: tz.TZDateTime.from(plan.when.toUtc(), tz.UTC),
          notificationDetails: _details,
          androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
          payload: 'inbox',
        );
        return true;
      } on Object catch (error) {
        debugPrint('OS scheduling unavailable, using foreground timer: $error');
      }
    }

    final delay = plan.when.difference(DateTime.now());
    if (delay.isNegative) return false;
    _timers[plan.key] = Timer(delay, () {
      _timers.remove(plan.key);
      show(AgentNotification(
        id: plan.key,
        title: plan.title,
        body: plan.body,
        kind: 'schedule_reminder',
        status: 'delivered',
        channel: 'inapp',
        data: {'schedule_id': plan.scheduleId},
        createdAt: DateTime.now(),
      ));
    });
    return true;
  }

  Future<void> cancel(String key) async {
    _timers.remove(key)?.cancel();
    if (!_ready) return;
    try {
      await _plugin.cancel(id: key.hashCode & 0x7fffffff);
    } on Object catch (error) {
      debugPrint('Could not cancel notification: $error');
    }
  }

  /// Cancels process-local timers without touching OS-scheduled reminders.
  void cancelForegroundTimers() {
    for (final timer in _timers.values) {
      timer.cancel();
    }
    _timers.clear();
  }

  Future<void> cancelAll() async {
    for (final timer in _timers.values) {
      timer.cancel();
    }
    _timers.clear();
    if (!_ready) return;
    try {
      await _plugin.cancelAll();
    } on Object catch (error) {
      debugPrint('Could not cancel notifications: $error');
    }
  }
}
