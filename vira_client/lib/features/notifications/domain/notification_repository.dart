import '../../../generated/api/api.dart';

abstract interface class NotificationRepository {
  Future<PageNotification> notifications({String? cursor});
  Future<void> markRead(String notificationId);
  Future<PageInboxMessage> inbox({String? cursor});
}
