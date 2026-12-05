import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/providers.dart';
import '../../../generated/api/api.dart';
import '../data/notification_repository_impl.dart';
import '../domain/notification_repository.dart';

final notificationRepositoryProvider = Provider<NotificationRepository>(
  (ref) => NotificationRepositoryImpl(ref.watch(apiClientProvider)),
);

class NotificationState {
  const NotificationState({
    this.notifications = const [],
    this.inbox = const [],
    this.loading = false,
    this.error,
  });

  final List<Notification> notifications;
  final List<InboxMessage> inbox;
  final bool loading;
  final String? error;

  int get unread => notifications.where((item) => item.read != true).length;

  NotificationState copyWith({
    List<Notification>? notifications,
    List<InboxMessage>? inbox,
    bool? loading,
    String? error,
    bool clearError = false,
  }) {
    return NotificationState(
      notifications: notifications ?? this.notifications,
      inbox: inbox ?? this.inbox,
      loading: loading ?? this.loading,
      error: clearError ? null : (error ?? this.error),
    );
  }
}

final notificationsProvider =
    NotifierProvider.autoDispose<NotificationsController, NotificationState>(
      NotificationsController.new,
    );

class NotificationsController extends AutoDisposeNotifier<NotificationState> {
  @override
  NotificationState build() {
    unawaited(Future.microtask(load));
    return const NotificationState(loading: true);
  }

  NotificationRepository get _repository =>
      ref.read(notificationRepositoryProvider);

  Future<void> load() async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      final notifications = await _repository.notifications();
      final inbox = await _repository.inbox();
      state = state.copyWith(
        notifications: notifications.items,
        inbox: inbox.items,
        loading: false,
      );
    } catch (error) {
      state = state.copyWith(loading: false, error: error.toString());
    }
  }

  Future<void> markRead(Notification notification) async {
    if (notification.read == true) {
      return;
    }
    state = state.copyWith(
      notifications: [
        for (final item in state.notifications)
          if (item.notificationId == notification.notificationId)
            Notification(
              notificationId: item.notificationId,
              userId: item.userId,
              title: item.title,
              body: item.body,
              read: true,
            )
          else
            item,
      ],
    );
    try {
      await _repository.markRead(notification.notificationId);
    } catch (error) {
      state = state.copyWith(error: error.toString());
    }
  }
}
