// Generated from docs/reference/openapi-app-v1.json. Do not edit.

class AccountSummary {
  const AccountSummary({this.serverVersion, required this.user});

  final String? serverVersion;
  final AppUser user;

  factory AccountSummary.fromJson(Map<String, dynamic> json) => AccountSummary(
    serverVersion: json['server_version'] as String?,
    user: AppUser.fromJson(json['user'] as Map<String, dynamic>),
  );

  Map<String, dynamic> toJson() => {
    'server_version': serverVersion,
    'user': user.toJson(),
  };
}

class AgentDefinition {
  const AgentDefinition({
    required this.description,
    this.hidden,
    this.maxSteps,
    this.maxTokens,
    this.mode,
    this.model,
    required this.name,
    this.policy,
    required this.prompt,
    this.strategy,
    this.tools,
    this.userId,
  });

  final String description;
  final bool? hidden;
  final int? maxSteps;
  final int? maxTokens;
  final AgentMode? mode;
  final String? model;
  final String name;
  final String? policy;
  final String prompt;
  final String? strategy;
  final List<String>? tools;
  final int? userId;

  factory AgentDefinition.fromJson(Map<String, dynamic> json) =>
      AgentDefinition(
        description: json['description'] as String,
        hidden: json['hidden'] as bool?,
        maxSteps: (json['max_steps'] as num?)?.toInt(),
        maxTokens: (json['max_tokens'] as num?)?.toInt(),
        mode: json['mode'] as String?,
        model: json['model'] as String?,
        name: json['name'] as String,
        policy: json['policy'] as String?,
        prompt: json['prompt'] as String,
        strategy: json['strategy'] as String?,
        tools: (json['tools'] as List<dynamic>?)
            ?.map((item) => item as String)
            .toList(),
        userId: (json['user_id'] as num?)?.toInt(),
      );

  Map<String, dynamic> toJson() => {
    'description': description,
    'hidden': hidden,
    'max_steps': maxSteps,
    'max_tokens': maxTokens,
    'mode': mode,
    'model': model,
    'name': name,
    'policy': policy,
    'prompt': prompt,
    'strategy': strategy,
    'tools': tools,
    'user_id': userId,
  };
}

typedef AgentMode = String;

class AgentSummary {
  const AgentSummary({
    required this.agentId,
    this.builtIn,
    this.description,
    this.mode,
    this.model,
    required this.name,
    this.ownedByUser,
    this.strategy,
  });

  final String agentId;
  final bool? builtIn;
  final String? description;
  final String? mode;
  final String? model;
  final String name;
  final bool? ownedByUser;
  final String? strategy;

  factory AgentSummary.fromJson(Map<String, dynamic> json) => AgentSummary(
    agentId: json['agent_id'] as String,
    builtIn: json['built_in'] as bool?,
    description: json['description'] as String?,
    mode: json['mode'] as String?,
    model: json['model'] as String?,
    name: json['name'] as String,
    ownedByUser: json['owned_by_user'] as bool?,
    strategy: json['strategy'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'agent_id': agentId,
    'built_in': builtIn,
    'description': description,
    'mode': mode,
    'model': model,
    'name': name,
    'owned_by_user': ownedByUser,
    'strategy': strategy,
  };
}

class AppUser {
  const AppUser({
    this.organizationIds,
    required this.publicId,
    required this.roles,
    required this.userId,
    required this.username,
  });

  final List<String>? organizationIds;
  final String publicId;
  final List<String> roles;
  final int userId;
  final String username;

  factory AppUser.fromJson(Map<String, dynamic> json) => AppUser(
    organizationIds: (json['organization_ids'] as List<dynamic>?)
        ?.map((item) => item as String)
        .toList(),
    publicId: json['public_id'] as String,
    roles: (json['roles'] as List<dynamic>)
        .map((item) => item as String)
        .toList(),
    userId: (json['user_id'] as num).toInt(),
    username: json['username'] as String,
  );

  Map<String, dynamic> toJson() => {
    'organization_ids': organizationIds,
    'public_id': publicId,
    'roles': roles,
    'user_id': userId,
    'username': username,
  };
}

class ApprovalDecision {
  const ApprovalDecision({this.reason, this.scope, this.ttlMinutes});

  final String? reason;
  final String? scope;
  final int? ttlMinutes;

  factory ApprovalDecision.fromJson(Map<String, dynamic> json) =>
      ApprovalDecision(
        reason: json['reason'] as String?,
        scope: json['scope'] as String?,
        ttlMinutes: (json['ttl_minutes'] as num?)?.toInt(),
      );

  Map<String, dynamic> toJson() => {
    'reason': reason,
    'scope': scope,
    'ttl_minutes': ttlMinutes,
  };
}

class ApprovalDto {
  const ApprovalDto({
    this.action,
    required this.approvalId,
    this.expiresAt,
    this.resource,
    this.runId,
    this.status,
    this.tool,
  });

  final String? action;
  final String approvalId;
  final String? expiresAt;
  final String? resource;
  final String? runId;
  final String? status;
  final String? tool;

  factory ApprovalDto.fromJson(Map<String, dynamic> json) => ApprovalDto(
    action: json['action'] as String?,
    approvalId: json['approval_id'] as String,
    expiresAt: json['expires_at'] as String?,
    resource: json['resource'] as String?,
    runId: json['run_id'] as String?,
    status: json['status'] as String?,
    tool: json['tool'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'action': action,
    'approval_id': approvalId,
    'expires_at': expiresAt,
    'resource': resource,
    'run_id': runId,
    'status': status,
    'tool': tool,
  };
}

class AuditEntry {
  const AuditEntry({
    required this.auditId,
    this.createdAt,
    this.detail,
    required this.eventType,
    this.userId,
  });

  final String auditId;
  final String? createdAt;
  final String? detail;
  final String eventType;
  final int? userId;

  factory AuditEntry.fromJson(Map<String, dynamic> json) => AuditEntry(
    auditId: json['audit_id'] as String,
    createdAt: json['created_at'] as String?,
    detail: json['detail'] as String?,
    eventType: json['event_type'] as String,
    userId: (json['user_id'] as num?)?.toInt(),
  );

  Map<String, dynamic> toJson() => {
    'audit_id': auditId,
    'created_at': createdAt,
    'detail': detail,
    'event_type': eventType,
    'user_id': userId,
  };
}

class BodyUploadDocumentAppV1KnowledgeDocumentsUploadPost {
  const BodyUploadDocumentAppV1KnowledgeDocumentsUploadPost({
    required this.file,
  });

  final String file;

  factory BodyUploadDocumentAppV1KnowledgeDocumentsUploadPost.fromJson(
    Map<String, dynamic> json,
  ) => BodyUploadDocumentAppV1KnowledgeDocumentsUploadPost(
    file: json['file'] as String,
  );

  Map<String, dynamic> toJson() => {'file': file};
}

class BootstrapResponse {
  const BootstrapResponse({
    this.agents,
    required this.capabilities,
    required this.models,
    this.organization,
    required this.server,
    required this.user,
    this.workspaces,
  });

  final List<AgentDefinition>? agents;
  final Capabilities capabilities;
  final ModelCatalog models;
  final OrganizationSummary? organization;
  final ServerInfo server;
  final AppUser user;
  final List<WorkspaceSummary>? workspaces;

  factory BootstrapResponse.fromJson(
    Map<String, dynamic> json,
  ) => BootstrapResponse(
    agents: (json['agents'] as List<dynamic>?)
        ?.map((item) => AgentDefinition.fromJson(item as Map<String, dynamic>))
        .toList(),
    capabilities: Capabilities.fromJson(
      json['capabilities'] as Map<String, dynamic>,
    ),
    models: ModelCatalog.fromJson(json['models'] as Map<String, dynamic>),
    organization: json['organization'] == null
        ? null
        : OrganizationSummary.fromJson(
            json['organization'] as Map<String, dynamic>,
          ),
    server: ServerInfo.fromJson(json['server'] as Map<String, dynamic>),
    user: AppUser.fromJson(json['user'] as Map<String, dynamic>),
    workspaces: (json['workspaces'] as List<dynamic>?)
        ?.map((item) => WorkspaceSummary.fromJson(item as Map<String, dynamic>))
        .toList(),
  );

  Map<String, dynamic> toJson() => {
    'agents': agents?.map((item) => item.toJson()).toList(),
    'capabilities': capabilities.toJson(),
    'models': models.toJson(),
    'organization': organization?.toJson(),
    'server': server.toJson(),
    'user': user.toJson(),
    'workspaces': workspaces?.map((item) => item.toJson()).toList(),
  };
}

class Capabilities {
  const Capabilities({
    this.admin,
    this.approvals,
    this.chat,
    this.devEnvironment,
    this.devices,
    this.knowledge,
    this.notifications,
    this.uploads,
  });

  final bool? admin;
  final bool? approvals;
  final bool? chat;
  final bool? devEnvironment;
  final bool? devices;
  final bool? knowledge;
  final bool? notifications;
  final bool? uploads;

  factory Capabilities.fromJson(Map<String, dynamic> json) => Capabilities(
    admin: json['admin'] as bool?,
    approvals: json['approvals'] as bool?,
    chat: json['chat'] as bool?,
    devEnvironment: json['dev_environment'] as bool?,
    devices: json['devices'] as bool?,
    knowledge: json['knowledge'] as bool?,
    notifications: json['notifications'] as bool?,
    uploads: json['uploads'] as bool?,
  );

  Map<String, dynamic> toJson() => {
    'admin': admin,
    'approvals': approvals,
    'chat': chat,
    'dev_environment': devEnvironment,
    'devices': devices,
    'knowledge': knowledge,
    'notifications': notifications,
    'uploads': uploads,
  };
}

class ClientEventBatch {
  const ClientEventBatch({this.events});

  final List<ClientEventBody>? events;

  factory ClientEventBatch.fromJson(Map<String, dynamic> json) =>
      ClientEventBatch(
        events: (json['events'] as List<dynamic>?)
            ?.map(
              (item) => ClientEventBody.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
      );

  Map<String, dynamic> toJson() => {
    'events': events?.map((item) => item.toJson()).toList(),
  };
}

class ClientEventBody {
  const ClientEventBody({
    this.deviceId,
    required this.eventId,
    required this.eventType,
    required this.occurredAt,
    this.payload,
    this.schemaVersion,
  });

  final String? deviceId;
  final String eventId;
  final String eventType;
  final String occurredAt;
  final Map<String, dynamic>? payload;
  final int? schemaVersion;

  factory ClientEventBody.fromJson(Map<String, dynamic> json) =>
      ClientEventBody(
        deviceId: json['device_id'] as String?,
        eventId: json['event_id'] as String,
        eventType: json['event_type'] as String,
        occurredAt: json['occurred_at'] as String,
        payload: (json['payload'] as Map?)?.cast<String, dynamic>(),
        schemaVersion: (json['schema_version'] as num?)?.toInt(),
      );

  Map<String, dynamic> toJson() => {
    'device_id': deviceId,
    'event_id': eventId,
    'event_type': eventType,
    'occurred_at': occurredAt,
    'payload': payload,
    'schema_version': schemaVersion,
  };
}

class CommandAck {
  const CommandAck({this.result, this.status});

  final String? result;
  final String? status;

  factory CommandAck.fromJson(Map<String, dynamic> json) => CommandAck(
    result: json['result'] as String?,
    status: json['status'] as String?,
  );

  Map<String, dynamic> toJson() => {'result': result, 'status': status};
}

class Consent {
  const Consent({
    required this.deviceId,
    required this.eventType,
    required this.granted,
    this.updatedAt,
  });

  final String deviceId;
  final String eventType;
  final bool granted;
  final String? updatedAt;

  factory Consent.fromJson(Map<String, dynamic> json) => Consent(
    deviceId: json['device_id'] as String,
    eventType: json['event_type'] as String,
    granted: json['granted'] as bool,
    updatedAt: json['updated_at'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'device_id': deviceId,
    'event_type': eventType,
    'granted': granted,
    'updated_at': updatedAt,
  };
}

class ConversationCreate {
  const ConversationCreate({this.agentId, this.title, this.workspaceId});

  final String? agentId;
  final String? title;
  final String? workspaceId;

  factory ConversationCreate.fromJson(Map<String, dynamic> json) =>
      ConversationCreate(
        agentId: json['agent_id'] as String?,
        title: json['title'] as String?,
        workspaceId: json['workspace_id'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'agent_id': agentId,
    'title': title,
    'workspace_id': workspaceId,
  };
}

class ConversationSummary {
  const ConversationSummary({
    required this.agentId,
    this.archived,
    required this.conversationId,
    this.lastMessagePreview,
    required this.title,
    this.updatedAt,
  });

  final String agentId;
  final bool? archived;
  final String conversationId;
  final String? lastMessagePreview;
  final String title;
  final String? updatedAt;

  factory ConversationSummary.fromJson(Map<String, dynamic> json) =>
      ConversationSummary(
        agentId: json['agent_id'] as String,
        archived: json['archived'] as bool?,
        conversationId: json['conversation_id'] as String,
        lastMessagePreview: json['last_message_preview'] as String?,
        title: json['title'] as String,
        updatedAt: json['updated_at'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'agent_id': agentId,
    'archived': archived,
    'conversation_id': conversationId,
    'last_message_preview': lastMessagePreview,
    'title': title,
    'updated_at': updatedAt,
  };
}

class ConversationUpdate {
  const ConversationUpdate({this.archived, this.title});

  final bool? archived;
  final String? title;

  factory ConversationUpdate.fromJson(Map<String, dynamic> json) =>
      ConversationUpdate(
        archived: json['archived'] as bool?,
        title: json['title'] as String?,
      );

  Map<String, dynamic> toJson() => {'archived': archived, 'title': title};
}

class Device {
  const Device({
    this.appVersion,
    this.capabilities,
    required this.deviceId,
    this.lastSeenAt,
    required this.name,
    required this.platform,
    this.status,
    required this.userId,
    this.visibility,
  });

  final String? appVersion;
  final List<String>? capabilities;
  final String deviceId;
  final String? lastSeenAt;
  final String name;
  final String platform;
  final String? status;
  final int userId;
  final String? visibility;

  factory Device.fromJson(Map<String, dynamic> json) => Device(
    appVersion: json['app_version'] as String?,
    capabilities: (json['capabilities'] as List<dynamic>?)
        ?.map((item) => item as String)
        .toList(),
    deviceId: json['device_id'] as String,
    lastSeenAt: json['last_seen_at'] as String?,
    name: json['name'] as String,
    platform: json['platform'] as String,
    status: json['status'] as String?,
    userId: (json['user_id'] as num).toInt(),
    visibility: json['visibility'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'app_version': appVersion,
    'capabilities': capabilities,
    'device_id': deviceId,
    'last_seen_at': lastSeenAt,
    'name': name,
    'platform': platform,
    'status': status,
    'user_id': userId,
    'visibility': visibility,
  };
}

class DeviceCommand {
  const DeviceCommand({
    this.acknowledgedAt,
    required this.commandId,
    required this.commandType,
    this.createdAt,
    required this.deviceId,
    this.payload,
    this.result,
    this.status,
  });

  final String? acknowledgedAt;
  final String commandId;
  final String commandType;
  final String? createdAt;
  final String deviceId;
  final Map<String, dynamic>? payload;
  final String? result;
  final String? status;

  factory DeviceCommand.fromJson(Map<String, dynamic> json) => DeviceCommand(
    acknowledgedAt: json['acknowledged_at'] as String?,
    commandId: json['command_id'] as String,
    commandType: json['command_type'] as String,
    createdAt: json['created_at'] as String?,
    deviceId: json['device_id'] as String,
    payload: (json['payload'] as Map?)?.cast<String, dynamic>(),
    result: json['result'] as String?,
    status: json['status'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'acknowledged_at': acknowledgedAt,
    'command_id': commandId,
    'command_type': commandType,
    'created_at': createdAt,
    'device_id': deviceId,
    'payload': payload,
    'result': result,
    'status': status,
  };
}

class DeviceCommandBody {
  const DeviceCommandBody({required this.commandType, this.payload});

  final String commandType;
  final Map<String, dynamic>? payload;

  factory DeviceCommandBody.fromJson(Map<String, dynamic> json) =>
      DeviceCommandBody(
        commandType: json['command_type'] as String,
        payload: (json['payload'] as Map?)?.cast<String, dynamic>(),
      );

  Map<String, dynamic> toJson() => {
    'command_type': commandType,
    'payload': payload,
  };
}

class DeviceConsentBody {
  const DeviceConsentBody({required this.eventType, required this.granted});

  final String eventType;
  final bool granted;

  factory DeviceConsentBody.fromJson(Map<String, dynamic> json) =>
      DeviceConsentBody(
        eventType: json['event_type'] as String,
        granted: json['granted'] as bool,
      );

  Map<String, dynamic> toJson() => {
    'event_type': eventType,
    'granted': granted,
  };
}

class DeviceRegistration {
  const DeviceRegistration({required this.credential, required this.device});

  final String credential;
  final Device device;

  factory DeviceRegistration.fromJson(Map<String, dynamic> json) =>
      DeviceRegistration(
        credential: json['credential'] as String,
        device: Device.fromJson(json['device'] as Map<String, dynamic>),
      );

  Map<String, dynamic> toJson() => {
    'credential': credential,
    'device': device.toJson(),
  };
}

class DeviceUpdateBody {
  const DeviceUpdateBody({this.name, this.visibility});

  final String? name;
  final String? visibility;

  factory DeviceUpdateBody.fromJson(Map<String, dynamic> json) =>
      DeviceUpdateBody(
        name: json['name'] as String?,
        visibility: json['visibility'] as String?,
      );

  Map<String, dynamic> toJson() => {'name': name, 'visibility': visibility};
}

class DocumentFileRequest {
  const DocumentFileRequest({
    required this.contentBase64,
    required this.filename,
    this.organizationId,
    this.source,
    this.title,
  });

  final String contentBase64;
  final String filename;
  final String? organizationId;
  final String? source;
  final String? title;

  factory DocumentFileRequest.fromJson(Map<String, dynamic> json) =>
      DocumentFileRequest(
        contentBase64: json['content_base64'] as String,
        filename: json['filename'] as String,
        organizationId: json['organization_id'] as String?,
        source: json['source'] as String?,
        title: json['title'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'content_base64': contentBase64,
    'filename': filename,
    'organization_id': organizationId,
    'source': source,
    'title': title,
  };
}

class DocumentSummary {
  const DocumentSummary({
    this.chunkCount,
    required this.documentId,
    this.organizationId,
    this.source,
    required this.title,
    this.version,
  });

  final int? chunkCount;
  final String documentId;
  final String? organizationId;
  final String? source;
  final String title;
  final int? version;

  factory DocumentSummary.fromJson(Map<String, dynamic> json) =>
      DocumentSummary(
        chunkCount: (json['chunk_count'] as num?)?.toInt(),
        documentId: json['document_id'] as String,
        organizationId: json['organization_id'] as String?,
        source: json['source'] as String?,
        title: json['title'] as String,
        version: (json['version'] as num?)?.toInt(),
      );

  Map<String, dynamic> toJson() => {
    'chunk_count': chunkCount,
    'document_id': documentId,
    'organization_id': organizationId,
    'source': source,
    'title': title,
    'version': version,
  };
}

class EnvironmentStatus {
  const EnvironmentStatus({
    this.image,
    this.lastError,
    this.networkEnabled,
    this.startedAt,
    this.state,
  });

  final String? image;
  final String? lastError;
  final bool? networkEnabled;
  final String? startedAt;
  final String? state;

  factory EnvironmentStatus.fromJson(Map<String, dynamic> json) =>
      EnvironmentStatus(
        image: json['image'] as String?,
        lastError: json['last_error'] as String?,
        networkEnabled: json['network_enabled'] as bool?,
        startedAt: json['started_at'] as String?,
        state: json['state'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'image': image,
    'last_error': lastError,
    'network_enabled': networkEnabled,
    'started_at': startedAt,
    'state': state,
  };
}

class ExecRequest {
  const ExecRequest({required this.command, this.timeoutSeconds});

  final String command;
  final int? timeoutSeconds;

  factory ExecRequest.fromJson(Map<String, dynamic> json) => ExecRequest(
    command: json['command'] as String,
    timeoutSeconds: (json['timeout_seconds'] as num?)?.toInt(),
  );

  Map<String, dynamic> toJson() => {
    'command': command,
    'timeout_seconds': timeoutSeconds,
  };
}

class FileWrite {
  const FileWrite({required this.content, required this.path});

  final String content;
  final String path;

  factory FileWrite.fromJson(Map<String, dynamic> json) => FileWrite(
    content: json['content'] as String,
    path: json['path'] as String,
  );

  Map<String, dynamic> toJson() => {'content': content, 'path': path};
}

class HTTPValidationError {
  const HTTPValidationError({this.detail});

  final List<ValidationError>? detail;

  factory HTTPValidationError.fromJson(Map<String, dynamic> json) =>
      HTTPValidationError(
        detail: (json['detail'] as List<dynamic>?)
            ?.map(
              (item) => ValidationError.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
      );

  Map<String, dynamic> toJson() => {
    'detail': detail?.map((item) => item.toJson()).toList(),
  };
}

class InboxMessage {
  const InboxMessage({
    required this.content,
    this.createdAt,
    required this.messageId,
    this.recipientId,
    this.senderId,
  });

  final String content;
  final String? createdAt;
  final String messageId;
  final String? recipientId;
  final String? senderId;

  factory InboxMessage.fromJson(Map<String, dynamic> json) => InboxMessage(
    content: json['content'] as String,
    createdAt: json['created_at'] as String?,
    messageId: json['message_id'] as String,
    recipientId: json['recipient_id'] as String?,
    senderId: json['sender_id'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'content': content,
    'created_at': createdAt,
    'message_id': messageId,
    'recipient_id': recipientId,
    'sender_id': senderId,
  };
}

class IngestResult {
  const IngestResult({
    this.accepted,
    this.rateLimited,
    this.reasons,
    this.rejected,
  });

  final int? accepted;
  final int? rateLimited;
  final List<String>? reasons;
  final int? rejected;

  factory IngestResult.fromJson(Map<String, dynamic> json) => IngestResult(
    accepted: (json['accepted'] as num?)?.toInt(),
    rateLimited: (json['rate_limited'] as num?)?.toInt(),
    reasons: (json['reasons'] as List<dynamic>?)
        ?.map((item) => item as String)
        .toList(),
    rejected: (json['rejected'] as num?)?.toInt(),
  );

  Map<String, dynamic> toJson() => {
    'accepted': accepted,
    'rate_limited': rateLimited,
    'reasons': reasons,
    'rejected': rejected,
  };
}

class InsightSummary {
  const InsightSummary({
    required this.day,
    required this.deviceId,
    this.eventCount,
    this.focusMinutes,
    this.screenMinutes,
    this.summary,
    this.topEventTypes,
  });

  final String day;
  final String deviceId;
  final int? eventCount;
  final int? focusMinutes;
  final int? screenMinutes;
  final String? summary;
  final List<String>? topEventTypes;

  factory InsightSummary.fromJson(Map<String, dynamic> json) => InsightSummary(
    day: json['day'] as String,
    deviceId: json['device_id'] as String,
    eventCount: (json['event_count'] as num?)?.toInt(),
    focusMinutes: (json['focus_minutes'] as num?)?.toInt(),
    screenMinutes: (json['screen_minutes'] as num?)?.toInt(),
    summary: json['summary'] as String?,
    topEventTypes: (json['top_event_types'] as List<dynamic>?)
        ?.map((item) => item as String)
        .toList(),
  );

  Map<String, dynamic> toJson() => {
    'day': day,
    'device_id': deviceId,
    'event_count': eventCount,
    'focus_minutes': focusMinutes,
    'screen_minutes': screenMinutes,
    'summary': summary,
    'top_event_types': topEventTypes,
  };
}

class Job {
  const Job({
    this.attempts,
    this.availableAt,
    this.createdAt,
    this.error,
    required this.jobId,
    this.maxAttempts,
    this.payload,
    this.status,
    required this.type,
  });

  final int? attempts;
  final String? availableAt;
  final String? createdAt;
  final String? error;
  final String jobId;
  final int? maxAttempts;
  final Map<String, dynamic>? payload;
  final JobStatus? status;
  final String type;

  factory Job.fromJson(Map<String, dynamic> json) => Job(
    attempts: (json['attempts'] as num?)?.toInt(),
    availableAt: json['available_at'] as String?,
    createdAt: json['created_at'] as String?,
    error: json['error'] as String?,
    jobId: json['job_id'] as String,
    maxAttempts: (json['max_attempts'] as num?)?.toInt(),
    payload: (json['payload'] as Map?)?.cast<String, dynamic>(),
    status: json['status'] as String?,
    type: json['type'] as String,
  );

  Map<String, dynamic> toJson() => {
    'attempts': attempts,
    'available_at': availableAt,
    'created_at': createdAt,
    'error': error,
    'job_id': jobId,
    'max_attempts': maxAttempts,
    'payload': payload,
    'status': status,
    'type': type,
  };
}

class JobHandle {
  const JobHandle({required this.jobId, this.status});

  final String jobId;
  final String? status;

  factory JobHandle.fromJson(Map<String, dynamic> json) => JobHandle(
    jobId: json['job_id'] as String,
    status: json['status'] as String?,
  );

  Map<String, dynamic> toJson() => {'job_id': jobId, 'status': status};
}

typedef JobStatus = String;

class KnowledgeCreate {
  const KnowledgeCreate({
    required this.content,
    this.kind,
    this.organizationId,
    this.scope,
    this.title,
  });

  final String content;
  final String? kind;
  final String? organizationId;
  final String? scope;
  final String? title;

  factory KnowledgeCreate.fromJson(Map<String, dynamic> json) =>
      KnowledgeCreate(
        content: json['content'] as String,
        kind: json['kind'] as String?,
        organizationId: json['organization_id'] as String?,
        scope: json['scope'] as String?,
        title: json['title'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'content': content,
    'kind': kind,
    'organization_id': organizationId,
    'scope': scope,
    'title': title,
  };
}

class KnowledgeFeedbackBody {
  const KnowledgeFeedbackBody({this.muted, this.note, this.useful});

  final bool? muted;
  final String? note;
  final bool? useful;

  factory KnowledgeFeedbackBody.fromJson(Map<String, dynamic> json) =>
      KnowledgeFeedbackBody(
        muted: json['muted'] as bool?,
        note: json['note'] as String?,
        useful: json['useful'] as bool?,
      );

  Map<String, dynamic> toJson() => {
    'muted': muted,
    'note': note,
    'useful': useful,
  };
}

class KnowledgeItemDto {
  const KnowledgeItemDto({
    required this.excerpt,
    required this.itemId,
    required this.kind,
    required this.scope,
    this.score,
    required this.status,
    required this.title,
    this.updatedAt,
  });

  final String excerpt;
  final String itemId;
  final String kind;
  final String scope;
  final double? score;
  final String status;
  final String title;
  final String? updatedAt;

  factory KnowledgeItemDto.fromJson(Map<String, dynamic> json) =>
      KnowledgeItemDto(
        excerpt: json['excerpt'] as String,
        itemId: json['item_id'] as String,
        kind: json['kind'] as String,
        scope: json['scope'] as String,
        score: (json['score'] as num?)?.toDouble(),
        status: json['status'] as String,
        title: json['title'] as String,
        updatedAt: json['updated_at'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'excerpt': excerpt,
    'item_id': itemId,
    'kind': kind,
    'scope': scope,
    'score': score,
    'status': status,
    'title': title,
    'updated_at': updatedAt,
  };
}

class KnowledgePromote {
  const KnowledgePromote({this.organizationId, required this.targetScope});

  final String? organizationId;
  final String targetScope;

  factory KnowledgePromote.fromJson(Map<String, dynamic> json) =>
      KnowledgePromote(
        organizationId: json['organization_id'] as String?,
        targetScope: json['target_scope'] as String,
      );

  Map<String, dynamic> toJson() => {
    'organization_id': organizationId,
    'target_scope': targetScope,
  };
}

class KnowledgeRevision {
  const KnowledgeRevision({
    required this.content,
    this.createdAt,
    required this.itemId,
    required this.revisionId,
    required this.version,
  });

  final String content;
  final String? createdAt;
  final String itemId;
  final String revisionId;
  final int version;

  factory KnowledgeRevision.fromJson(Map<String, dynamic> json) =>
      KnowledgeRevision(
        content: json['content'] as String,
        createdAt: json['created_at'] as String?,
        itemId: json['item_id'] as String,
        revisionId: json['revision_id'] as String,
        version: (json['version'] as num).toInt(),
      );

  Map<String, dynamic> toJson() => {
    'content': content,
    'created_at': createdAt,
    'item_id': itemId,
    'revision_id': revisionId,
    'version': version,
  };
}

class KnowledgeUpdate {
  const KnowledgeUpdate({required this.content, this.note});

  final String content;
  final String? note;

  factory KnowledgeUpdate.fromJson(Map<String, dynamic> json) =>
      KnowledgeUpdate(
        content: json['content'] as String,
        note: json['note'] as String?,
      );

  Map<String, dynamic> toJson() => {'content': content, 'note': note};
}

class LoginRequest {
  const LoginRequest({
    this.deviceName,
    required this.password,
    required this.username,
  });

  final String? deviceName;
  final String password;
  final String username;

  factory LoginRequest.fromJson(Map<String, dynamic> json) => LoginRequest(
    deviceName: json['device_name'] as String?,
    password: json['password'] as String,
    username: json['username'] as String,
  );

  Map<String, dynamic> toJson() => {
    'device_name': deviceName,
    'password': password,
    'username': username,
  };
}

class LoginResponse {
  const LoginResponse({
    required this.accessToken,
    required this.expiresAt,
    this.tokenType,
    required this.user,
  });

  final String accessToken;
  final String expiresAt;
  final String? tokenType;
  final AppUser user;

  factory LoginResponse.fromJson(Map<String, dynamic> json) => LoginResponse(
    accessToken: json['access_token'] as String,
    expiresAt: json['expires_at'] as String,
    tokenType: json['token_type'] as String?,
    user: AppUser.fromJson(json['user'] as Map<String, dynamic>),
  );

  Map<String, dynamic> toJson() => {
    'access_token': accessToken,
    'expires_at': expiresAt,
    'token_type': tokenType,
    'user': user.toJson(),
  };
}

class MessageDto {
  const MessageDto({
    this.attachments,
    required this.content,
    this.createdAt,
    required this.messageId,
    required this.role,
    this.runId,
  });

  final List<Map<String, dynamic>>? attachments;
  final String content;
  final String? createdAt;
  final String messageId;
  final String role;
  final String? runId;

  factory MessageDto.fromJson(Map<String, dynamic> json) => MessageDto(
    attachments: (json['attachments'] as List<dynamic>?)
        ?.map((item) => (item as Map).cast<String, dynamic>())
        .toList(),
    content: json['content'] as String,
    createdAt: json['created_at'] as String?,
    messageId: json['message_id'] as String,
    role: json['role'] as String,
    runId: json['run_id'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'attachments': attachments,
    'content': content,
    'created_at': createdAt,
    'message_id': messageId,
    'role': role,
    'run_id': runId,
  };
}

class ModelCatalog {
  const ModelCatalog({required this.defaultModel, this.models});

  final String defaultModel;
  final List<ModelInfo>? models;

  factory ModelCatalog.fromJson(Map<String, dynamic> json) => ModelCatalog(
    defaultModel: json['default_model'] as String,
    models: (json['models'] as List<dynamic>?)
        ?.map((item) => ModelInfo.fromJson(item as Map<String, dynamic>))
        .toList(),
  );

  Map<String, dynamic> toJson() => {
    'default_model': defaultModel,
    'models': models?.map((item) => item.toJson()).toList(),
  };
}

class ModelInfo {
  const ModelInfo({
    this.available,
    this.contextWindow,
    this.defaultValue,
    required this.name,
    required this.provider,
  });

  final bool? available;
  final int? contextWindow;
  final bool? defaultValue;
  final String name;
  final String provider;

  factory ModelInfo.fromJson(Map<String, dynamic> json) => ModelInfo(
    available: json['available'] as bool?,
    contextWindow: (json['context_window'] as num?)?.toInt(),
    defaultValue: json['default'] as bool?,
    name: json['name'] as String,
    provider: json['provider'] as String,
  );

  Map<String, dynamic> toJson() => {
    'available': available,
    'context_window': contextWindow,
    'default': defaultValue,
    'name': name,
    'provider': provider,
  };
}

class ModelSelect {
  const ModelSelect({this.model, required this.provider});

  final String? model;
  final String provider;

  factory ModelSelect.fromJson(Map<String, dynamic> json) => ModelSelect(
    model: json['model'] as String?,
    provider: json['provider'] as String,
  );

  Map<String, dynamic> toJson() => {'model': model, 'provider': provider};
}

class Notification {
  const Notification({
    required this.body,
    this.delivered,
    this.deliveryDetail,
    required this.notificationId,
    this.read,
    required this.title,
    required this.userId,
  });

  final String body;
  final bool? delivered;
  final String? deliveryDetail;
  final String notificationId;
  final bool? read;
  final String title;
  final int userId;

  factory Notification.fromJson(Map<String, dynamic> json) => Notification(
    body: json['body'] as String,
    delivered: json['delivered'] as bool?,
    deliveryDetail: json['delivery_detail'] as String?,
    notificationId: json['notification_id'] as String,
    read: json['read'] as bool?,
    title: json['title'] as String,
    userId: (json['user_id'] as num).toInt(),
  );

  Map<String, dynamic> toJson() => {
    'body': body,
    'delivered': delivered,
    'delivery_detail': deliveryDetail,
    'notification_id': notificationId,
    'read': read,
    'title': title,
    'user_id': userId,
  };
}

class Organization {
  const Organization({
    required this.name,
    required this.organizationId,
    required this.ownerUserId,
    required this.slug,
  });

  final String name;
  final String organizationId;
  final int ownerUserId;
  final String slug;

  factory Organization.fromJson(Map<String, dynamic> json) => Organization(
    name: json['name'] as String,
    organizationId: json['organization_id'] as String,
    ownerUserId: (json['owner_user_id'] as num).toInt(),
    slug: json['slug'] as String,
  );

  Map<String, dynamic> toJson() => {
    'name': name,
    'organization_id': organizationId,
    'owner_user_id': ownerUserId,
    'slug': slug,
  };
}

class OrganizationSummary {
  const OrganizationSummary({
    this.name,
    required this.organizationId,
    this.role,
  });

  final String? name;
  final String organizationId;
  final String? role;

  factory OrganizationSummary.fromJson(Map<String, dynamic> json) =>
      OrganizationSummary(
        name: json['name'] as String?,
        organizationId: json['organization_id'] as String,
        role: json['role'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'name': name,
    'organization_id': organizationId,
    'role': role,
  };
}

class PageAgentSummary {
  const PageAgentSummary({required this.items, this.nextCursor});

  final List<AgentSummary> items;
  final String? nextCursor;

  factory PageAgentSummary.fromJson(Map<String, dynamic> json) =>
      PageAgentSummary(
        items: (json['items'] as List<dynamic>)
            .map((item) => AgentSummary.fromJson(item as Map<String, dynamic>))
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageApprovalDto {
  const PageApprovalDto({required this.items, this.nextCursor});

  final List<ApprovalDto> items;
  final String? nextCursor;

  factory PageApprovalDto.fromJson(Map<String, dynamic> json) =>
      PageApprovalDto(
        items: (json['items'] as List<dynamic>)
            .map((item) => ApprovalDto.fromJson(item as Map<String, dynamic>))
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageAuditEntry {
  const PageAuditEntry({required this.items, this.nextCursor});

  final List<AuditEntry> items;
  final String? nextCursor;

  factory PageAuditEntry.fromJson(Map<String, dynamic> json) => PageAuditEntry(
    items: (json['items'] as List<dynamic>)
        .map((item) => AuditEntry.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageConsent {
  const PageConsent({required this.items, this.nextCursor});

  final List<Consent> items;
  final String? nextCursor;

  factory PageConsent.fromJson(Map<String, dynamic> json) => PageConsent(
    items: (json['items'] as List<dynamic>)
        .map((item) => Consent.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageConversationSummary {
  const PageConversationSummary({required this.items, this.nextCursor});

  final List<ConversationSummary> items;
  final String? nextCursor;

  factory PageConversationSummary.fromJson(Map<String, dynamic> json) =>
      PageConversationSummary(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) =>
                  ConversationSummary.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageDeviceCommand {
  const PageDeviceCommand({required this.items, this.nextCursor});

  final List<DeviceCommand> items;
  final String? nextCursor;

  factory PageDeviceCommand.fromJson(Map<String, dynamic> json) =>
      PageDeviceCommand(
        items: (json['items'] as List<dynamic>)
            .map((item) => DeviceCommand.fromJson(item as Map<String, dynamic>))
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageDevice {
  const PageDevice({required this.items, this.nextCursor});

  final List<Device> items;
  final String? nextCursor;

  factory PageDevice.fromJson(Map<String, dynamic> json) => PageDevice(
    items: (json['items'] as List<dynamic>)
        .map((item) => Device.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageDocumentSummary {
  const PageDocumentSummary({required this.items, this.nextCursor});

  final List<DocumentSummary> items;
  final String? nextCursor;

  factory PageDocumentSummary.fromJson(Map<String, dynamic> json) =>
      PageDocumentSummary(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) => DocumentSummary.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageInboxMessage {
  const PageInboxMessage({required this.items, this.nextCursor});

  final List<InboxMessage> items;
  final String? nextCursor;

  factory PageInboxMessage.fromJson(Map<String, dynamic> json) =>
      PageInboxMessage(
        items: (json['items'] as List<dynamic>)
            .map((item) => InboxMessage.fromJson(item as Map<String, dynamic>))
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageInsightSummary {
  const PageInsightSummary({required this.items, this.nextCursor});

  final List<InsightSummary> items;
  final String? nextCursor;

  factory PageInsightSummary.fromJson(Map<String, dynamic> json) =>
      PageInsightSummary(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) => InsightSummary.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageJob {
  const PageJob({required this.items, this.nextCursor});

  final List<Job> items;
  final String? nextCursor;

  factory PageJob.fromJson(Map<String, dynamic> json) => PageJob(
    items: (json['items'] as List<dynamic>)
        .map((item) => Job.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageKnowledgeItemDto {
  const PageKnowledgeItemDto({required this.items, this.nextCursor});

  final List<KnowledgeItemDto> items;
  final String? nextCursor;

  factory PageKnowledgeItemDto.fromJson(Map<String, dynamic> json) =>
      PageKnowledgeItemDto(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) => KnowledgeItemDto.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageKnowledgeRevision {
  const PageKnowledgeRevision({required this.items, this.nextCursor});

  final List<KnowledgeRevision> items;
  final String? nextCursor;

  factory PageKnowledgeRevision.fromJson(Map<String, dynamic> json) =>
      PageKnowledgeRevision(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) =>
                  KnowledgeRevision.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageMessageDto {
  const PageMessageDto({required this.items, this.nextCursor});

  final List<MessageDto> items;
  final String? nextCursor;

  factory PageMessageDto.fromJson(Map<String, dynamic> json) => PageMessageDto(
    items: (json['items'] as List<dynamic>)
        .map((item) => MessageDto.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageNotification {
  const PageNotification({required this.items, this.nextCursor});

  final List<Notification> items;
  final String? nextCursor;

  factory PageNotification.fromJson(Map<String, dynamic> json) =>
      PageNotification(
        items: (json['items'] as List<dynamic>)
            .map((item) => Notification.fromJson(item as Map<String, dynamic>))
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageOrganization {
  const PageOrganization({required this.items, this.nextCursor});

  final List<Organization> items;
  final String? nextCursor;

  factory PageOrganization.fromJson(Map<String, dynamic> json) =>
      PageOrganization(
        items: (json['items'] as List<dynamic>)
            .map((item) => Organization.fromJson(item as Map<String, dynamic>))
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageRun {
  const PageRun({required this.items, this.nextCursor});

  final List<Run> items;
  final String? nextCursor;

  factory PageRun.fromJson(Map<String, dynamic> json) => PageRun(
    items: (json['items'] as List<dynamic>)
        .map((item) => Run.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageTrendPoint {
  const PageTrendPoint({required this.items, this.nextCursor});

  final List<TrendPoint> items;
  final String? nextCursor;

  factory PageTrendPoint.fromJson(Map<String, dynamic> json) => PageTrendPoint(
    items: (json['items'] as List<dynamic>)
        .map((item) => TrendPoint.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageUser {
  const PageUser({required this.items, this.nextCursor});

  final List<User> items;
  final String? nextCursor;

  factory PageUser.fromJson(Map<String, dynamic> json) => PageUser(
    items: (json['items'] as List<dynamic>)
        .map((item) => User.fromJson(item as Map<String, dynamic>))
        .toList(),
    nextCursor: json['next_cursor'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageWorkspaceFileEntry {
  const PageWorkspaceFileEntry({required this.items, this.nextCursor});

  final List<WorkspaceFileEntry> items;
  final String? nextCursor;

  factory PageWorkspaceFileEntry.fromJson(Map<String, dynamic> json) =>
      PageWorkspaceFileEntry(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) =>
                  WorkspaceFileEntry.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageWorkspaceSnapshot {
  const PageWorkspaceSnapshot({required this.items, this.nextCursor});

  final List<WorkspaceSnapshot> items;
  final String? nextCursor;

  factory PageWorkspaceSnapshot.fromJson(Map<String, dynamic> json) =>
      PageWorkspaceSnapshot(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) =>
                  WorkspaceSnapshot.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PageWorkspaceSummary {
  const PageWorkspaceSummary({required this.items, this.nextCursor});

  final List<WorkspaceSummary> items;
  final String? nextCursor;

  factory PageWorkspaceSummary.fromJson(Map<String, dynamic> json) =>
      PageWorkspaceSummary(
        items: (json['items'] as List<dynamic>)
            .map(
              (item) => WorkspaceSummary.fromJson(item as Map<String, dynamic>),
            )
            .toList(),
        nextCursor: json['next_cursor'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'items': items.map((item) => item.toJson()).toList(),
    'next_cursor': nextCursor,
  };
}

class PairingClaim {
  const PairingClaim({
    this.appVersion,
    this.capabilities,
    required this.code,
    required this.name,
    required this.platform,
  });

  final String? appVersion;
  final List<String>? capabilities;
  final String code;
  final String name;
  final String platform;

  factory PairingClaim.fromJson(Map<String, dynamic> json) => PairingClaim(
    appVersion: json['app_version'] as String?,
    capabilities: (json['capabilities'] as List<dynamic>?)
        ?.map((item) => item as String)
        .toList(),
    code: json['code'] as String,
    name: json['name'] as String,
    platform: json['platform'] as String,
  );

  Map<String, dynamic> toJson() => {
    'app_version': appVersion,
    'capabilities': capabilities,
    'code': code,
    'name': name,
    'platform': platform,
  };
}

class PairingCreate {
  const PairingCreate({this.deviceName, this.ttlSeconds});

  final String? deviceName;
  final int? ttlSeconds;

  factory PairingCreate.fromJson(Map<String, dynamic> json) => PairingCreate(
    deviceName: json['device_name'] as String?,
    ttlSeconds: (json['ttl_seconds'] as num?)?.toInt(),
  );

  Map<String, dynamic> toJson() => {
    'device_name': deviceName,
    'ttl_seconds': ttlSeconds,
  };
}

class PairingSession {
  const PairingSession({
    required this.code,
    required this.expiresAt,
    required this.pairingId,
    this.qrPayload,
    this.status,
    required this.userId,
  });

  final String code;
  final String expiresAt;
  final String pairingId;
  final String? qrPayload;
  final String? status;
  final int userId;

  factory PairingSession.fromJson(Map<String, dynamic> json) => PairingSession(
    code: json['code'] as String,
    expiresAt: json['expires_at'] as String,
    pairingId: json['pairing_id'] as String,
    qrPayload: json['qr_payload'] as String?,
    status: json['status'] as String?,
    userId: (json['user_id'] as num).toInt(),
  );

  Map<String, dynamic> toJson() => {
    'code': code,
    'expires_at': expiresAt,
    'pairing_id': pairingId,
    'qr_payload': qrPayload,
    'status': status,
    'user_id': userId,
  };
}

class PasswordChange {
  const PasswordChange({
    required this.currentPassword,
    required this.newPassword,
  });

  final String currentPassword;
  final String newPassword;

  factory PasswordChange.fromJson(Map<String, dynamic> json) => PasswordChange(
    currentPassword: json['current_password'] as String,
    newPassword: json['new_password'] as String,
  );

  Map<String, dynamic> toJson() => {
    'current_password': currentPassword,
    'new_password': newPassword,
  };
}

class RefreshRequest {
  const RefreshRequest({this.accessToken});

  final String? accessToken;

  factory RefreshRequest.fromJson(Map<String, dynamic> json) =>
      RefreshRequest(accessToken: json['access_token'] as String?);

  Map<String, dynamic> toJson() => {'access_token': accessToken};
}

class Run {
  const Run({
    this.agentId,
    this.branchOfRunId,
    this.checkpointId,
    required this.conversationId,
    this.createdAt,
    this.depth,
    this.error,
    this.parentRunId,
    this.result,
    required this.runId,
    this.status,
    this.updatedAt,
    required this.userId,
  });

  final String? agentId;
  final String? branchOfRunId;
  final String? checkpointId;
  final String conversationId;
  final String? createdAt;
  final int? depth;
  final String? error;
  final String? parentRunId;
  final String? result;
  final String runId;
  final RunStatus? status;
  final String? updatedAt;
  final int userId;

  factory Run.fromJson(Map<String, dynamic> json) => Run(
    agentId: json['agent_id'] as String?,
    branchOfRunId: json['branch_of_run_id'] as String?,
    checkpointId: json['checkpoint_id'] as String?,
    conversationId: json['conversation_id'] as String,
    createdAt: json['created_at'] as String?,
    depth: (json['depth'] as num?)?.toInt(),
    error: json['error'] as String?,
    parentRunId: json['parent_run_id'] as String?,
    result: json['result'] as String?,
    runId: json['run_id'] as String,
    status: json['status'] as String?,
    updatedAt: json['updated_at'] as String?,
    userId: (json['user_id'] as num).toInt(),
  );

  Map<String, dynamic> toJson() => {
    'agent_id': agentId,
    'branch_of_run_id': branchOfRunId,
    'checkpoint_id': checkpointId,
    'conversation_id': conversationId,
    'created_at': createdAt,
    'depth': depth,
    'error': error,
    'parent_run_id': parentRunId,
    'result': result,
    'run_id': runId,
    'status': status,
    'updated_at': updatedAt,
    'user_id': userId,
  };
}

class RunEventDto {
  const RunEventDto({
    this.payload,
    required this.runId,
    required this.sequence,
    required this.type,
  });

  final Map<String, dynamic>? payload;
  final String runId;
  final int sequence;
  final String type;

  factory RunEventDto.fromJson(Map<String, dynamic> json) => RunEventDto(
    payload: (json['payload'] as Map?)?.cast<String, dynamic>(),
    runId: json['run_id'] as String,
    sequence: (json['sequence'] as num).toInt(),
    type: json['type'] as String,
  );

  Map<String, dynamic> toJson() => {
    'payload': payload,
    'run_id': runId,
    'sequence': sequence,
    'type': type,
  };
}

typedef RunStatus = String;

class RunTimeline {
  const RunTimeline({this.events, this.messages, required this.run});

  final List<RunEventDto>? events;
  final List<Map<String, dynamic>>? messages;
  final Run run;

  factory RunTimeline.fromJson(Map<String, dynamic> json) => RunTimeline(
    events: (json['events'] as List<dynamic>?)
        ?.map((item) => RunEventDto.fromJson(item as Map<String, dynamic>))
        .toList(),
    messages: (json['messages'] as List<dynamic>?)
        ?.map((item) => (item as Map).cast<String, dynamic>())
        .toList(),
    run: Run.fromJson(json['run'] as Map<String, dynamic>),
  );

  Map<String, dynamic> toJson() => {
    'events': events?.map((item) => item.toJson()).toList(),
    'messages': messages,
    'run': run.toJson(),
  };
}

class SendMessageRequest {
  const SendMessageRequest({
    this.attachmentIds,
    required this.content,
    this.idempotencyKey,
    this.workspaceId,
  });

  final List<String>? attachmentIds;
  final String content;
  final String? idempotencyKey;
  final String? workspaceId;

  factory SendMessageRequest.fromJson(Map<String, dynamic> json) =>
      SendMessageRequest(
        attachmentIds: (json['attachment_ids'] as List<dynamic>?)
            ?.map((item) => item as String)
            .toList(),
        content: json['content'] as String,
        idempotencyKey: json['idempotency_key'] as String?,
        workspaceId: json['workspace_id'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'attachment_ids': attachmentIds,
    'content': content,
    'idempotency_key': idempotencyKey,
    'workspace_id': workspaceId,
  };
}

class SendReceipt {
  const SendReceipt({
    required this.messageId,
    required this.runId,
    this.status,
    required this.streamUrl,
  });

  final String messageId;
  final String runId;
  final String? status;
  final String streamUrl;

  factory SendReceipt.fromJson(Map<String, dynamic> json) => SendReceipt(
    messageId: json['message_id'] as String,
    runId: json['run_id'] as String,
    status: json['status'] as String?,
    streamUrl: json['stream_url'] as String,
  );

  Map<String, dynamic> toJson() => {
    'message_id': messageId,
    'run_id': runId,
    'status': status,
    'stream_url': streamUrl,
  };
}

class ServerInfo {
  const ServerInfo({this.environment, this.protocol, this.version});

  final String? environment;
  final String? protocol;
  final String? version;

  factory ServerInfo.fromJson(Map<String, dynamic> json) => ServerInfo(
    environment: json['environment'] as String?,
    protocol: json['protocol'] as String?,
    version: json['version'] as String?,
  );

  Map<String, dynamic> toJson() => {
    'environment': environment,
    'protocol': protocol,
    'version': version,
  };
}

class SnapshotCreate {
  const SnapshotCreate({this.label});

  final String? label;

  factory SnapshotCreate.fromJson(Map<String, dynamic> json) =>
      SnapshotCreate(label: json['label'] as String?);

  Map<String, dynamic> toJson() => {'label': label};
}

class TrendPoint {
  const TrendPoint({
    required this.day,
    this.eventCount,
    this.focusMinutes,
    this.screenMinutes,
  });

  final String day;
  final int? eventCount;
  final int? focusMinutes;
  final int? screenMinutes;

  factory TrendPoint.fromJson(Map<String, dynamic> json) => TrendPoint(
    day: json['day'] as String,
    eventCount: (json['event_count'] as num?)?.toInt(),
    focusMinutes: (json['focus_minutes'] as num?)?.toInt(),
    screenMinutes: (json['screen_minutes'] as num?)?.toInt(),
  );

  Map<String, dynamic> toJson() => {
    'day': day,
    'event_count': eventCount,
    'focus_minutes': focusMinutes,
    'screen_minutes': screenMinutes,
  };
}

class User {
  const User({
    required this.publicId,
    this.role,
    this.status,
    required this.userId,
    required this.username,
  });

  final String publicId;
  final String? role;
  final String? status;
  final int userId;
  final String username;

  factory User.fromJson(Map<String, dynamic> json) => User(
    publicId: json['public_id'] as String,
    role: json['role'] as String?,
    status: json['status'] as String?,
    userId: (json['user_id'] as num).toInt(),
    username: json['username'] as String,
  );

  Map<String, dynamic> toJson() => {
    'public_id': publicId,
    'role': role,
    'status': status,
    'user_id': userId,
    'username': username,
  };
}

class UserCreateRequest {
  const UserCreateRequest({
    required this.password,
    this.role,
    required this.username,
  });

  final String password;
  final String? role;
  final String username;

  factory UserCreateRequest.fromJson(Map<String, dynamic> json) =>
      UserCreateRequest(
        password: json['password'] as String,
        role: json['role'] as String?,
        username: json['username'] as String,
      );

  Map<String, dynamic> toJson() => {
    'password': password,
    'role': role,
    'username': username,
  };
}

class UserUpdateRequest {
  const UserUpdateRequest({this.role, this.status});

  final String? role;
  final String? status;

  factory UserUpdateRequest.fromJson(Map<String, dynamic> json) =>
      UserUpdateRequest(
        role: json['role'] as String?,
        status: json['status'] as String?,
      );

  Map<String, dynamic> toJson() => {'role': role, 'status': status};
}

class ValidationError {
  const ValidationError({
    this.ctx,
    this.input,
    required this.loc,
    required this.msg,
    required this.type,
  });

  final Map<String, dynamic>? ctx;
  final dynamic input;
  final List<dynamic> loc;
  final String msg;
  final String type;

  factory ValidationError.fromJson(Map<String, dynamic> json) =>
      ValidationError(
        ctx: (json['ctx'] as Map?)?.cast<String, dynamic>(),
        input: json['input'],
        loc: (json['loc'] as List<dynamic>).map((item) => item).toList(),
        msg: json['msg'] as String,
        type: json['type'] as String,
      );

  Map<String, dynamic> toJson() => {
    'ctx': ctx,
    'input': input,
    'loc': loc,
    'msg': msg,
    'type': type,
  };
}

class WorkspaceCreate {
  const WorkspaceCreate({required this.name, this.organizationId});

  final String name;
  final String? organizationId;

  factory WorkspaceCreate.fromJson(Map<String, dynamic> json) =>
      WorkspaceCreate(
        name: json['name'] as String,
        organizationId: json['organization_id'] as String?,
      );

  Map<String, dynamic> toJson() => {
    'name': name,
    'organization_id': organizationId,
  };
}

class WorkspaceFileContent {
  const WorkspaceFileContent({
    required this.content,
    required this.path,
    this.size,
    this.truncated,
  });

  final String content;
  final String path;
  final int? size;
  final bool? truncated;

  factory WorkspaceFileContent.fromJson(Map<String, dynamic> json) =>
      WorkspaceFileContent(
        content: json['content'] as String,
        path: json['path'] as String,
        size: (json['size'] as num?)?.toInt(),
        truncated: json['truncated'] as bool?,
      );

  Map<String, dynamic> toJson() => {
    'content': content,
    'path': path,
    'size': size,
    'truncated': truncated,
  };
}

class WorkspaceFileEntry {
  const WorkspaceFileEntry({
    required this.kind,
    required this.name,
    required this.path,
    this.size,
  });

  final String kind;
  final String name;
  final String path;
  final int? size;

  factory WorkspaceFileEntry.fromJson(Map<String, dynamic> json) =>
      WorkspaceFileEntry(
        kind: json['kind'] as String,
        name: json['name'] as String,
        path: json['path'] as String,
        size: (json['size'] as num?)?.toInt(),
      );

  Map<String, dynamic> toJson() => {
    'kind': kind,
    'name': name,
    'path': path,
    'size': size,
  };
}

class WorkspaceSnapshot {
  const WorkspaceSnapshot({
    this.createdAt,
    this.label,
    this.path,
    required this.snapshotId,
    required this.userId,
    required this.workspaceId,
  });

  final String? createdAt;
  final String? label;
  final String? path;
  final String snapshotId;
  final int userId;
  final String workspaceId;

  factory WorkspaceSnapshot.fromJson(Map<String, dynamic> json) =>
      WorkspaceSnapshot(
        createdAt: json['created_at'] as String?,
        label: json['label'] as String?,
        path: json['path'] as String?,
        snapshotId: json['snapshot_id'] as String,
        userId: (json['user_id'] as num).toInt(),
        workspaceId: json['workspace_id'] as String,
      );

  Map<String, dynamic> toJson() => {
    'created_at': createdAt,
    'label': label,
    'path': path,
    'snapshot_id': snapshotId,
    'user_id': userId,
    'workspace_id': workspaceId,
  };
}

class WorkspaceSummary {
  const WorkspaceSummary({
    required this.environment,
    required this.name,
    this.organizationId,
    required this.ownerUserId,
    required this.usage,
    required this.workspaceId,
  });

  final EnvironmentStatus environment;
  final String name;
  final String? organizationId;
  final int ownerUserId;
  final WorkspaceUsageDto usage;
  final String workspaceId;

  factory WorkspaceSummary.fromJson(Map<String, dynamic> json) =>
      WorkspaceSummary(
        environment: EnvironmentStatus.fromJson(
          json['environment'] as Map<String, dynamic>,
        ),
        name: json['name'] as String,
        organizationId: json['organization_id'] as String?,
        ownerUserId: (json['owner_user_id'] as num).toInt(),
        usage: WorkspaceUsageDto.fromJson(
          json['usage'] as Map<String, dynamic>,
        ),
        workspaceId: json['workspace_id'] as String,
      );

  Map<String, dynamic> toJson() => {
    'environment': environment.toJson(),
    'name': name,
    'organization_id': organizationId,
    'owner_user_id': ownerUserId,
    'usage': usage.toJson(),
    'workspace_id': workspaceId,
  };
}

class WorkspaceUpdate {
  const WorkspaceUpdate({required this.name});

  final String name;

  factory WorkspaceUpdate.fromJson(Map<String, dynamic> json) =>
      WorkspaceUpdate(name: json['name'] as String);

  Map<String, dynamic> toJson() => {'name': name};
}

class WorkspaceUsageDto {
  const WorkspaceUsageDto({this.bytes, this.files, this.percent, this.quota});

  final int? bytes;
  final int? files;
  final double? percent;
  final int? quota;

  factory WorkspaceUsageDto.fromJson(Map<String, dynamic> json) =>
      WorkspaceUsageDto(
        bytes: (json['bytes'] as num?)?.toInt(),
        files: (json['files'] as num?)?.toInt(),
        percent: (json['percent'] as num?)?.toDouble(),
        quota: (json['quota'] as num?)?.toInt(),
      );

  Map<String, dynamic> toJson() => {
    'bytes': bytes,
    'files': files,
    'percent': percent,
    'quota': quota,
  };
}
