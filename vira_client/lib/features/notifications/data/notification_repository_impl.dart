import '../../../core/network/api_client.dart';
import '../../../generated/api/api.dart';
import '../domain/notification_repository.dart';

class NotificationRepositoryImpl implements NotificationRepository {
  NotificationRepositoryImpl(this._api);

  final ApiClient _api;

  @override
  Future<PageNotification> notifications({String? cursor}) {
    return _api.notifications(cursor: cursor);
  }

  @override
  Future<void> markRead(String notificationId) {
    return _api.markNotificationRead(notificationId);
  }

  @override
  Future<PageInboxMessage> inbox({String? cursor}) {
    return _api.inbox(cursor: cursor);
  }
}
