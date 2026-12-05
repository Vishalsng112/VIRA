// Generated from docs/reference/openapi-app-v1.json. Do not edit.

abstract final class ApiPaths {
  static const String adminV1Audit = '/admin/v1/audit';
  static const String adminV1KnowledgeEvaluations =
      '/admin/v1/knowledge/evaluations';
  static const String adminV1KnowledgeHealth = '/admin/v1/knowledge/health';
  static const String adminV1KnowledgeReindex = '/admin/v1/knowledge/reindex';
  static const String adminV1OperationsHealth = '/admin/v1/operations/health';
  static const String adminV1OperationsJobs = '/admin/v1/operations/jobs';
  static const String adminV1Organizations = '/admin/v1/organizations';
  static const String adminV1Users = '/admin/v1/users';
  static const String adminV1UsersPublicId = '/admin/v1/users/{public_id}';
  static const String appV1Account = '/app/v1/account';
  static const String appV1AccountExport = '/app/v1/account/export';
  static const String appV1AccountPassword = '/app/v1/account/password';
  static const String appV1AccountSessionsRevokeAll =
      '/app/v1/account/sessions/revoke-all';
  static const String appV1Agents = '/app/v1/agents';
  static const String appV1Approvals = '/app/v1/approvals';
  static const String appV1ApprovalsApprovalIdApprove =
      '/app/v1/approvals/{approval_id}/approve';
  static const String appV1ApprovalsApprovalIdDeny =
      '/app/v1/approvals/{approval_id}/deny';
  static const String appV1AuthLogin = '/app/v1/auth/login';
  static const String appV1AuthLogout = '/app/v1/auth/logout';
  static const String appV1AuthMe = '/app/v1/auth/me';
  static const String appV1AuthRefresh = '/app/v1/auth/refresh';
  static const String appV1Bootstrap = '/app/v1/bootstrap';
  static const String appV1ClientCommands = '/app/v1/client/commands';
  static const String appV1ClientCommandsCommandIdAck =
      '/app/v1/client/commands/{command_id}/ack';
  static const String appV1ClientEvents = '/app/v1/client/events';
  static const String appV1Conversations = '/app/v1/conversations';
  static const String appV1ConversationsConversationId =
      '/app/v1/conversations/{conversation_id}';
  static const String appV1ConversationsConversationIdMessages =
      '/app/v1/conversations/{conversation_id}/messages';
  static const String appV1Devices = '/app/v1/devices';
  static const String appV1DevicesPairing = '/app/v1/devices/pairing';
  static const String appV1DevicesPairingClaim =
      '/app/v1/devices/pairing/claim';
  static const String appV1DevicesPairingPairingId =
      '/app/v1/devices/pairing/{pairing_id}';
  static const String appV1DevicesDeviceId = '/app/v1/devices/{device_id}';
  static const String appV1DevicesDeviceIdCommands =
      '/app/v1/devices/{device_id}/commands';
  static const String appV1DevicesDeviceIdConsent =
      '/app/v1/devices/{device_id}/consent';
  static const String appV1DevicesDeviceIdInsights =
      '/app/v1/devices/{device_id}/insights';
  static const String appV1DevicesDeviceIdTrend =
      '/app/v1/devices/{device_id}/trend';
  static const String appV1Inbox = '/app/v1/inbox';
  static const String appV1KnowledgeDocuments = '/app/v1/knowledge/documents';
  static const String appV1KnowledgeDocumentsUpload =
      '/app/v1/knowledge/documents/upload';
  static const String appV1KnowledgeDocumentsDocumentId =
      '/app/v1/knowledge/documents/{document_id}';
  static const String appV1KnowledgeItems = '/app/v1/knowledge/items';
  static const String appV1KnowledgeItemsItemId =
      '/app/v1/knowledge/items/{item_id}';
  static const String appV1KnowledgeItemsItemIdFeedback =
      '/app/v1/knowledge/items/{item_id}/feedback';
  static const String appV1KnowledgeItemsItemIdPromote =
      '/app/v1/knowledge/items/{item_id}/promote';
  static const String appV1KnowledgeItemsItemIdRevisions =
      '/app/v1/knowledge/items/{item_id}/revisions';
  static const String appV1KnowledgeItemsItemIdRollbackVersion =
      '/app/v1/knowledge/items/{item_id}/rollback/{version}';
  static const String appV1KnowledgeSearch = '/app/v1/knowledge/search';
  static const String appV1Models = '/app/v1/models';
  static const String appV1ModelsSelect = '/app/v1/models/select';
  static const String appV1Notifications = '/app/v1/notifications';
  static const String appV1NotificationsNotificationIdRead =
      '/app/v1/notifications/{notification_id}/read';
  static const String appV1Runs = '/app/v1/runs';
  static const String appV1RunsRunId = '/app/v1/runs/{run_id}';
  static const String appV1RunsRunIdCancel = '/app/v1/runs/{run_id}/cancel';
  static const String appV1RunsRunIdResume = '/app/v1/runs/{run_id}/resume';
  static const String appV1RunsRunIdStream = '/app/v1/runs/{run_id}/stream';
  static const String appV1RunsRunIdTimeline = '/app/v1/runs/{run_id}/timeline';
  static const String appV1Workspaces = '/app/v1/workspaces';
  static const String appV1WorkspacesWorkspaceId =
      '/app/v1/workspaces/{workspace_id}';
  static const String appV1WorkspacesWorkspaceIdEnvironment =
      '/app/v1/workspaces/{workspace_id}/environment';
  static const String appV1WorkspacesWorkspaceIdEnvironmentExec =
      '/app/v1/workspaces/{workspace_id}/environment/exec';
  static const String appV1WorkspacesWorkspaceIdEnvironmentJobsJobIdCancel =
      '/app/v1/workspaces/{workspace_id}/environment/jobs/{job_id}/cancel';
  static const String appV1WorkspacesWorkspaceIdEnvironmentJobsJobIdStream =
      '/app/v1/workspaces/{workspace_id}/environment/jobs/{job_id}/stream';
  static const String appV1WorkspacesWorkspaceIdEnvironmentReset =
      '/app/v1/workspaces/{workspace_id}/environment/reset';
  static const String appV1WorkspacesWorkspaceIdEnvironmentSnapshots =
      '/app/v1/workspaces/{workspace_id}/environment/snapshots';
  static const String appV1WorkspacesWorkspaceIdEnvironmentSnapshotsSnapshotId =
      '/app/v1/workspaces/{workspace_id}/environment/snapshots/{snapshot_id}';
  static const String
  appV1WorkspacesWorkspaceIdEnvironmentSnapshotsSnapshotIdRestore =
      '/app/v1/workspaces/{workspace_id}/environment/snapshots/{snapshot_id}/restore';
  static const String appV1WorkspacesWorkspaceIdEnvironmentStart =
      '/app/v1/workspaces/{workspace_id}/environment/start';
  static const String appV1WorkspacesWorkspaceIdEnvironmentStop =
      '/app/v1/workspaces/{workspace_id}/environment/stop';
  static const String appV1WorkspacesWorkspaceIdFile =
      '/app/v1/workspaces/{workspace_id}/file';
  static const String appV1WorkspacesWorkspaceIdFiles =
      '/app/v1/workspaces/{workspace_id}/files';

  static String resolve(String template, Map<String, String> values) {
    var path = template;
    for (final entry in values.entries) {
      path = path.replaceAll('{${entry.key}}', entry.value);
    }
    return path;
  }
}
