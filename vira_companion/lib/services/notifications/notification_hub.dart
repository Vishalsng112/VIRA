import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../app/app_controller.dart';
import '../../core/models/agent_inbox.dart';
import 'firebase_push.dart';
import 'local_notifications.dart';
import 'reminder_plan.dart';

/// Keeps a live notification stream open while VIRA Companion is connected.
///
/// This is the self-hosted transport: new notifications arrive over NDJSON and
/// are surfaced as native notifications. Remote delivery while the app is
/// closed uses the server's push relay channel instead.
class NotificationHub {
  NotificationHub._();

  static final NotificationHub instance = NotificationHub._();

  StreamSubscription<dynamic>? _subscription;
  Timer? _retry;
  Timer? _scheduleSync;
  final Set<String> _scheduledKeys = {};
  AppController? _controller;
  bool _running = false;
  Future<void>? _starting;
  int _attempt = 0;

  bool get running => _running;

  Future<void> start(AppController controller) {
    final starting = _starting;
    if (starting != null) return starting;
    if (_running) return Future.value();
    return _starting = _start(controller);
  }

  Future<void> _start(AppController controller) async {
    _controller = controller;
    _running = true;
    try {
      await LocalNotifications.instance.initialize(
        onOpen: () async => controller.requestModule('inbox'),
      );
      await PushRegistrationService.instance.start(controller);
      if (_running) {
        _connect();
        unawaited(_syncSchedules());
        _scheduleSync?.cancel();
        _scheduleSync = Timer.periodic(
          const Duration(minutes: 15),
          (_) => unawaited(_syncSchedules()),
        );
      }
    } on Object catch (error) {
      _running = false;
      debugPrint('Notification hub failed to start: $error');
    } finally {
      _starting = null;
    }
  }

  void stop() {
    _running = false;
    _starting = null;
    _retry?.cancel();
    _retry = null;
    _scheduleSync?.cancel();
    _scheduleSync = null;
    // OS-scheduled reminders intentionally survive leaving the app. Only the
    // in-process timers (Linux/web) are stopped here.
    LocalNotifications.instance.cancelForegroundTimers();
    _scheduledKeys.clear();
    _subscription?.cancel();
    _subscription = null;
  }

  Future<void> _syncSchedules() async {
    final controller = _controller;
    final api = controller?.api;
    if (controller == null || api == null || !controller.isConnected) return;
    if (!controller.notificationsEnabled) {
      for (final key in _scheduledKeys) {
        await LocalNotifications.instance.cancel(key);
      }
      _scheduledKeys.clear();
      return;
    }
    List<AgentSchedule> schedules;
    try {
      schedules = await api.agentSchedules();
    } on Object catch (error) {
      debugPrint('Could not sync notification schedules: $error');
      return;
    }
    final active = <String>{};
    for (final schedule in schedules) {
      final plan = planForSchedule(schedule);
      if (plan == null) {
        await LocalNotifications.instance.cancel('schedule:${schedule.id}');
        continue;
      }
      if (await LocalNotifications.instance.schedule(plan)) {
        active.add(plan.key);
      }
    }
    for (final key in _scheduledKeys.difference(active)) {
      await LocalNotifications.instance.cancel(key);
    }
    _scheduledKeys
      ..clear()
      ..addAll(active);
  }

  /// Requests notification permission, starting the local notification plugin
  /// first when the first-run permission screen asks before the stream is up.
  Future<bool> requestPermission({AppController? controller}) async {
    if (controller != null) await start(controller);
    final local = await LocalNotifications.instance.requestPermission();
    final push = await PushRegistrationService.instance.requestPermission();
    final granted = local || push;
    if (granted) unawaited(_syncSchedules());
    return granted;
  }

  void _connect() {
    if (!_running) return;
    final controller = _controller;
    final api = controller?.api;
    if (controller == null || api == null || !controller.isConnected) {
      _scheduleReconnect();
      return;
    }
    _subscription?.cancel();
    _subscription = api.streamNotifications().listen(
      (notification) {
        _attempt = 0;
        if (_controller?.notificationsEnabled ?? true) {
          LocalNotifications.instance.show(notification);
        }
      },
      onError: (Object error) {
        debugPrint('Notification stream error: $error');
        _scheduleReconnect();
      },
      onDone: _scheduleReconnect,
      cancelOnError: true,
    );
  }

  void _scheduleReconnect() {
    if (!_running || _retry != null) return;
    final seconds = switch (_attempt) {
      0 => 3,
      1 => 10,
      2 => 30,
      _ => 60,
    };
    _attempt = (_attempt + 1).clamp(0, 4);
    _retry = Timer(Duration(seconds: seconds), () {
      _retry = null;
      _connect();
    });
  }
}
