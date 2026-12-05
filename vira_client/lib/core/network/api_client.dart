import '../../generated/api/api.dart';

class ApiClient {
  ApiClient(this.generated, {this.onUnauthorized});

  final GeneratedApiClient generated;
  final void Function()? onUnauthorized;

  Future<T> _guard<T>(Future<T> Function() action) async {
    try {
      return await action();
    } on ApiException catch (error) {
      if (error.isAuthFailure) {
        onUnauthorized?.call();
      }
      rethrow;
    }
  }

  Future<bool> health() {
    return generated.get(
      '/livez',
      decode: (Object? value) => value is Map && value['status'] == 'ok',
    );
  }

  Future<LoginResponse> login(String username, String password) {
    return generated.post(
      ApiPaths.appV1AuthLogin,
      body: {'username': username, 'password': password},
      decode: (Object? value) =>
          LoginResponse.fromJson((value as Map).cast<String, dynamic>()),
    );
  }

  Future<AppUser> me() {
    return _guard(
      () => generated.get(
        ApiPaths.appV1AuthMe,
        decode: (Object? value) =>
            AppUser.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<BootstrapResponse> bootstrap() {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Bootstrap,
        decode: (Object? value) =>
            BootstrapResponse.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> logout() {
    return generated.delete(ApiPaths.appV1AuthLogout);
  }

  Future<PageAgentSummary> agents({String? cursor, int limit = 50}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Agents,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageAgentSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageConversationSummary> conversations({
    String? cursor,
    int limit = 30,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Conversations,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) => PageConversationSummary.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<ConversationSummary> createConversation({
    String title = '',
    String agentId = 'chat',
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1Conversations,
        body: {'title': title, 'agent_id': agentId},
        decode: (Object? value) => ConversationSummary.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<PageKnowledgeItemDto> searchKnowledge(String query) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1KnowledgeSearch,
        query: {'q': query},
        decode: (Object? value) => PageKnowledgeItemDto.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<PageMessageDto> messages(
    String conversationId, {
    String? cursor,
    int limit = 50,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1ConversationsConversationIdMessages.replaceFirst(
          '{conversation_id}',
          conversationId,
        ),
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageMessageDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<SendReceipt> sendMessage(
    String conversationId,
    String content, {
    String? workspaceId,
    String idempotencyKey = '',
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1ConversationsConversationIdMessages.replaceFirst(
          '{conversation_id}',
          conversationId,
        ),
        body: {
          'content': content,
          'workspace_id': workspaceId,
          'attachment_ids': <String>[],
          'idempotency_key': idempotencyKey,
        },
        decode: (Object? value) =>
            SendReceipt.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<Run> getRun(String runId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1RunsRunId.replaceFirst('{run_id}', runId),
        decode: (Object? value) =>
            Run.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> cancelRun(String runId) async {
    await _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1RunsRunIdCancel.replaceFirst('{run_id}', runId),
        decode: (Object? value) => value,
      ),
    );
  }

  Future<Run> resumeRun(String runId) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1RunsRunIdResume.replaceFirst('{run_id}', runId),
        decode: (Object? value) =>
            Run.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageApprovalDto> approvals({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Approvals,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageApprovalDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<ApprovalDto> approve(String approvalId) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1ApprovalsApprovalIdApprove.replaceFirst(
          '{approval_id}',
          approvalId,
        ),
        body: <String, Object?>{},
        decode: (Object? value) =>
            ApprovalDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<ApprovalDto> deny(String approvalId, {String reason = ''}) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1ApprovalsApprovalIdDeny.replaceFirst(
          '{approval_id}',
          approvalId,
        ),
        body: {'reason': reason},
        decode: (Object? value) =>
            ApprovalDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageWorkspaceSummary> workspaces({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Workspaces,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) => PageWorkspaceSummary.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<WorkspaceSummary> createWorkspace(String name) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1Workspaces,
        body: {'name': name},
        decode: (Object? value) =>
            WorkspaceSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<WorkspaceSummary> workspace(String workspaceId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1WorkspacesWorkspaceId.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        decode: (Object? value) =>
            WorkspaceSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<WorkspaceSummary> renameWorkspace(String workspaceId, String name) {
    return _guard(
      () => generated.patch(
        ApiPaths.appV1WorkspacesWorkspaceId.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: {'name': name},
        decode: (Object? value) =>
            WorkspaceSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> deleteWorkspace(String workspaceId) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1WorkspacesWorkspaceId.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
      ),
    );
  }

  Future<PageWorkspaceFileEntry> workspaceFiles(
    String workspaceId, {
    String path = '',
    String? cursor,
    int limit = 500,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1WorkspacesWorkspaceIdFiles.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        query: {'path': path, 'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) => PageWorkspaceFileEntry.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<WorkspaceFileContent> readWorkspaceFile(
    String workspaceId,
    String path, {
    int maxBytes = 0,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1WorkspacesWorkspaceIdFile.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        query: {'path': path, 'max_bytes': '$maxBytes'},
        decode: (Object? value) => WorkspaceFileContent.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<WorkspaceFileContent> writeWorkspaceFile(
    String workspaceId,
    String path,
    String content,
  ) {
    return _guard(
      () => generated.put(
        ApiPaths.appV1WorkspacesWorkspaceIdFile.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: {'path': path, 'content': content},
        decode: (Object? value) => WorkspaceFileContent.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<void> deleteWorkspaceFile(String workspaceId, String path) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1WorkspacesWorkspaceIdFile.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        query: {'path': path},
      ),
    );
  }

  Future<EnvironmentStatus> environment(String workspaceId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironment.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        decode: (Object? value) =>
            EnvironmentStatus.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<EnvironmentStatus> startEnvironment(String workspaceId) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentStart.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: <String, Object?>{},
        decode: (Object? value) =>
            EnvironmentStatus.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<EnvironmentStatus> stopEnvironment(String workspaceId) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentStop.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: <String, Object?>{},
        decode: (Object? value) =>
            EnvironmentStatus.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<EnvironmentStatus> resetEnvironment(String workspaceId) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentReset.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: <String, Object?>{},
        decode: (Object? value) =>
            EnvironmentStatus.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<JobHandle> execCommand(
    String workspaceId,
    String command, {
    int timeoutSeconds = 0,
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentExec.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: {'command': command, 'timeout_seconds': timeoutSeconds},
        decode: (Object? value) =>
            JobHandle.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Stream<ServerSentEvent> streamJob(String workspaceId, String jobId) async* {
    try {
      yield* generated.stream(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentJobsJobIdStream
            .replaceFirst('{workspace_id}', workspaceId)
            .replaceFirst('{job_id}', jobId),
      );
    } on ApiException catch (error) {
      if (error.isAuthFailure) {
        onUnauthorized?.call();
      }
      rethrow;
    }
  }

  Future<void> cancelJob(String workspaceId, String jobId) {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentJobsJobIdCancel
            .replaceFirst('{workspace_id}', workspaceId)
            .replaceFirst('{job_id}', jobId),
        body: <String, Object?>{},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<PageWorkspaceSnapshot> snapshots(
    String workspaceId, {
    String? cursor,
    int limit = 30,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentSnapshots.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) => PageWorkspaceSnapshot.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<WorkspaceSnapshot> createSnapshot(String workspaceId, String label) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentSnapshots.replaceFirst(
          '{workspace_id}',
          workspaceId,
        ),
        body: {'label': label},
        decode: (Object? value) =>
            WorkspaceSnapshot.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> restoreSnapshot(String workspaceId, String snapshotId) {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentSnapshotsSnapshotIdRestore
            .replaceFirst('{workspace_id}', workspaceId)
            .replaceFirst('{snapshot_id}', snapshotId),
        body: <String, Object?>{},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<void> deleteSnapshot(String workspaceId, String snapshotId) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1WorkspacesWorkspaceIdEnvironmentSnapshotsSnapshotId
            .replaceFirst('{workspace_id}', workspaceId)
            .replaceFirst('{snapshot_id}', snapshotId),
      ),
    );
  }

  Future<PageKnowledgeItemDto> knowledgeSearch(
    String query, {
    String scopes = '',
    String kinds = '',
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1KnowledgeSearch,
        query: {'q': query, 'scopes': scopes, 'kinds': kinds},
        decode: (Object? value) => PageKnowledgeItemDto.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<PageKnowledgeItemDto> knowledgeItems({
    String? cursor,
    int limit = 30,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1KnowledgeItems,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) => PageKnowledgeItemDto.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<KnowledgeItemDto> createKnowledge({
    required String content,
    String scope = 'personal',
    String kind = 'note',
    String title = '',
    String? organizationId,
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1KnowledgeItems,
        body: {
          'content': content,
          'scope': scope,
          'kind': kind,
          'title': title,
          'organization_id': organizationId,
        },
        decode: (Object? value) =>
            KnowledgeItemDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<KnowledgeItemDto> updateKnowledge(
    String itemId,
    String content, {
    String note = '',
  }) {
    return _guard(
      () => generated.patch(
        ApiPaths.appV1KnowledgeItemsItemId.replaceFirst('{item_id}', itemId),
        body: {'content': content, 'note': note},
        decode: (Object? value) =>
            KnowledgeItemDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> deprecateKnowledge(String itemId) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1KnowledgeItemsItemId.replaceFirst('{item_id}', itemId),
      ),
    );
  }

  Future<PageKnowledgeRevision> knowledgeRevisions(
    String itemId, {
    String? cursor,
  }) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1KnowledgeItemsItemIdRevisions.replaceFirst(
          '{item_id}',
          itemId,
        ),
        query: {'cursor': cursor, 'limit': '50'},
        decode: (Object? value) => PageKnowledgeRevision.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<KnowledgeItemDto> rollbackKnowledge(String itemId, int version) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1KnowledgeItemsItemIdRollbackVersion
            .replaceFirst('{item_id}', itemId)
            .replaceFirst('{version}', '$version'),
        body: <String, Object?>{},
        decode: (Object? value) =>
            KnowledgeItemDto.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> knowledgeFeedback(
    String itemId, {
    required bool useful,
    bool muted = false,
    String note = '',
  }) {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1KnowledgeItemsItemIdFeedback.replaceFirst(
          '{item_id}',
          itemId,
        ),
        body: {'useful': useful, 'muted': muted, 'note': note},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<void> promoteKnowledge(
    String itemId, {
    required String targetScope,
    String? organizationId,
  }) {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1KnowledgeItemsItemIdPromote.replaceFirst(
          '{item_id}',
          itemId,
        ),
        body: {'target_scope': targetScope, 'organization_id': organizationId},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<PageDocumentSummary> documents({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1KnowledgeDocuments,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) => PageDocumentSummary.fromJson(
          (value as Map).cast<String, dynamic>(),
        ),
      ),
    );
  }

  Future<DocumentSummary> uploadDocument(
    String filename,
    List<int> bytes, {
    String title = '',
    String source = '',
    String? organizationId,
  }) {
    return _guard(
      () => generated.upload(
        ApiPaths.appV1KnowledgeDocumentsUpload,
        bytes: bytes,
        filename: filename,
        query: {
          'title': title,
          'source': source,
          'organization_id': organizationId ?? '',
        },
        decode: (Object? value) =>
            DocumentSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> deleteDocument(String documentId) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1KnowledgeDocumentsDocumentId.replaceFirst(
          '{document_id}',
          documentId,
        ),
      ),
    );
  }

  Future<PageDevice> devices({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Devices,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageDevice.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<Device> device(String deviceId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1DevicesDeviceId.replaceFirst('{device_id}', deviceId),
        decode: (Object? value) =>
            Device.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<Device> updateDevice(
    String deviceId, {
    String? name,
    String? visibility,
  }) {
    return _guard(
      () => generated.patch(
        ApiPaths.appV1DevicesDeviceId.replaceFirst('{device_id}', deviceId),
        body: {'name': name, 'visibility': visibility},
        decode: (Object? value) =>
            Device.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> revokeDevice(String deviceId) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1DevicesDeviceId.replaceFirst('{device_id}', deviceId),
      ),
    );
  }

  Future<PageInsightSummary> deviceInsights(String deviceId, {int days = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1DevicesDeviceIdInsights.replaceFirst(
          '{device_id}',
          deviceId,
        ),
        query: {'days': '$days', 'limit': '100'},
        decode: (Object? value) =>
            PageInsightSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageTrendPoint> deviceTrend(String deviceId, {int days = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1DevicesDeviceIdTrend.replaceFirst(
          '{device_id}',
          deviceId,
        ),
        query: {'days': '$days', 'limit': '365'},
        decode: (Object? value) =>
            PageTrendPoint.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageConsent> deviceConsent(String deviceId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1DevicesDeviceIdConsent.replaceFirst(
          '{device_id}',
          deviceId,
        ),
        decode: (Object? value) =>
            PageConsent.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<Consent> setDeviceConsent(
    String deviceId, {
    required String eventType,
    required bool granted,
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1DevicesDeviceIdConsent.replaceFirst(
          '{device_id}',
          deviceId,
        ),
        body: {'event_type': eventType, 'granted': granted},
        decode: (Object? value) =>
            Consent.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageDeviceCommand> deviceCommands(String deviceId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1DevicesDeviceIdCommands.replaceFirst(
          '{device_id}',
          deviceId,
        ),
        query: {'limit': '100'},
        decode: (Object? value) =>
            PageDeviceCommand.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<DeviceCommand> createDeviceCommand(
    String deviceId, {
    required String commandType,
    Map<String, dynamic> payload = const {},
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1DevicesDeviceIdCommands.replaceFirst(
          '{device_id}',
          deviceId,
        ),
        body: {'command_type': commandType, 'payload': payload},
        decode: (Object? value) =>
            DeviceCommand.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PairingSession> createPairing({
    String deviceName = '',
    int ttlSeconds = 600,
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.appV1DevicesPairing,
        body: {'device_name': deviceName, 'ttl_seconds': ttlSeconds},
        decode: (Object? value) =>
            PairingSession.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PairingSession> pairing(String pairingId) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1DevicesPairingPairingId.replaceFirst(
          '{pairing_id}',
          pairingId,
        ),
        decode: (Object? value) =>
            PairingSession.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> cancelPairing(String pairingId) {
    return _guard(
      () => generated.delete(
        ApiPaths.appV1DevicesPairingPairingId.replaceFirst(
          '{pairing_id}',
          pairingId,
        ),
      ),
    );
  }

  Future<DeviceRegistration> claimPairing({
    required String code,
    required String name,
    required String platform,
    String appVersion = '',
    List<String> capabilities = const [],
  }) {
    return generated.post(
      ApiPaths.appV1DevicesPairingClaim,
      body: {
        'code': code,
        'name': name,
        'platform': platform,
        'app_version': appVersion,
        'capabilities': capabilities,
      },
      decode: (Object? value) =>
          DeviceRegistration.fromJson((value as Map).cast<String, dynamic>()),
    );
  }

  Future<PageNotification> notifications({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Notifications,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageNotification.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> markNotificationRead(String notificationId) {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1NotificationsNotificationIdRead.replaceFirst(
          '{notification_id}',
          notificationId,
        ),
        body: <String, Object?>{},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<PageInboxMessage> inbox({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Inbox,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageInboxMessage.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<AccountSummary> account() {
    return _guard(
      () => generated.get(
        ApiPaths.appV1Account,
        decode: (Object? value) =>
            AccountSummary.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> changePassword(String current, String next) {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1AccountPassword,
        body: {'current_password': current, 'new_password': next},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<void> revokeAllSessions() {
    return _guard(
      () => generated.post<Object?>(
        ApiPaths.appV1AccountSessionsRevokeAll,
        body: <String, Object?>{},
        decode: (Object? value) => value,
      ),
    );
  }

  Future<Map<String, dynamic>> exportAccount() {
    return _guard(
      () => generated.get(
        ApiPaths.appV1AccountExport,
        decode: (Object? value) => (value as Map).cast<String, dynamic>(),
      ),
    );
  }

  Future<void> deleteAccount() {
    return _guard(() => generated.delete(ApiPaths.appV1Account));
  }

  Future<PageUser> adminUsers({String? cursor, int limit = 30}) {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1Users,
        query: {'cursor': cursor, 'limit': '$limit'},
        decode: (Object? value) =>
            PageUser.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<User> adminCreateUser({
    required String username,
    required String password,
    String role = 'user',
  }) {
    return _guard(
      () => generated.post(
        ApiPaths.adminV1Users,
        body: {'username': username, 'password': password, 'role': role},
        decode: (Object? value) =>
            User.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<User> adminUpdateUser(
    String publicId, {
    String? role,
    String? status,
  }) {
    return _guard(
      () => generated.patch(
        ApiPaths.adminV1UsersPublicId.replaceFirst('{public_id}', publicId),
        body: {'role': role, 'status': status},
        decode: (Object? value) =>
            User.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<void> adminDeleteUser(String publicId) {
    return _guard(
      () => generated.delete(
        ApiPaths.adminV1UsersPublicId.replaceFirst('{public_id}', publicId),
      ),
    );
  }

  Future<PageOrganization> adminOrganizations({String? cursor}) {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1Organizations,
        query: {'cursor': cursor, 'limit': '50'},
        decode: (Object? value) =>
            PageOrganization.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<PageAuditEntry> adminAudit({String? cursor}) {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1Audit,
        query: {'cursor': cursor, 'limit': '50'},
        decode: (Object? value) =>
            PageAuditEntry.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<Map<String, dynamic>> adminOperationsHealth() {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1OperationsHealth,
        decode: (Object? value) => (value as Map).cast<String, dynamic>(),
      ),
    );
  }

  Future<PageJob> adminJobs({String? cursor}) {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1OperationsJobs,
        query: {'cursor': cursor, 'limit': '50'},
        decode: (Object? value) =>
            PageJob.fromJson((value as Map).cast<String, dynamic>()),
      ),
    );
  }

  Future<Map<String, dynamic>> adminKnowledgeHealth() {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1KnowledgeHealth,
        decode: (Object? value) => (value as Map).cast<String, dynamic>(),
      ),
    );
  }

  Future<List<Map<String, dynamic>>> adminKnowledgeEvaluations() {
    return _guard(
      () => generated.get(
        ApiPaths.adminV1KnowledgeEvaluations,
        query: {'limit': '20'},
        decode: (Object? value) => (value as List<dynamic>)
            .map((item) => (item as Map).cast<String, dynamic>())
            .toList(),
      ),
    );
  }

  Future<Map<String, dynamic>> adminKnowledgeReindex() {
    return _guard(
      () => generated.post(
        ApiPaths.adminV1KnowledgeReindex,
        body: <String, Object?>{},
        decode: (Object? value) => (value as Map).cast<String, dynamic>(),
      ),
    );
  }

  Stream<ServerSentEvent> runStream(
    String runId, {
    String? lastEventId,
  }) async* {
    try {
      yield* generated.stream(
        ApiPaths.appV1RunsRunIdStream.replaceFirst('{run_id}', runId),
        lastEventId: lastEventId,
      );
    } on ApiException catch (error) {
      if (error.isAuthFailure) {
        onUnauthorized?.call();
      }
      rethrow;
    }
  }
}
