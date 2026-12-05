# Low-Level Design

This document specifies the class-level design of the client. Signatures are
normative; file placement is normative; names use the conventions in
[06-flutter-code-structure.md](06-flutter-code-structure.md). Code samples
contain no comments, matching the repository rule.

## 1. Core primitives

```text
lib/core/
  result/
    result.dart
    failure.dart
  network/
    api_client.dart
    api_config.dart
    auth_interceptor.dart
    endpoint_selector.dart
    retry_policy.dart
    sse_client.dart
    sse_event.dart
  db/
    app_database.dart
    migrations.dart
  logging/
    diagnostics.dart
    redactor.dart
  routing/
    router.dart
    routes.dart
    deep_link_parser.dart
  design/
  localization/
  connectivity/
    connectivity_monitor.dart
```

### Result

```dart
sealed class Result<T> {
  const Result();
}

final class Ok<T> extends Result<T> {
  const Ok(this.value);
  final T value;
}

final class Err<T> extends Result<T> {
  const Err(this.failure);
  final Failure failure;
}
```

All repository methods return `Future<Result<T>>`. Only infrastructure code
throws; the boundary catches, maps and returns a typed failure.

### Failure

```dart
sealed class Failure {
  const Failure({this.correlationId, this.detail});
  final String? correlationId;
  final String? detail;
}

final class AuthRequired extends Failure { const AuthRequired(); }
final class AuthForbidden extends Failure { const AuthForbidden(); }
final class ValidationFailure extends Failure {
  const ValidationFailure(this.fieldErrors);
  final Map<String, String> fieldErrors;
}
final class NotFoundFailure extends Failure { const NotFoundFailure(); }
final class ConflictFailure extends Failure { const ConflictFailure(); }
final class RateLimited extends Failure {
  const RateLimited(this.retryAfter);
  final Duration retryAfter;
}
final class OfflineFailure extends Failure { const OfflineFailure(); }
final class ServerFailure extends Failure {
  const ServerFailure({this.statusCode, super.correlationId});
  final int? statusCode;
}
final class StreamInterrupted extends Failure { const StreamInterrupted(); }
final class CapabilityMissing extends Failure {
  const CapabilityMissing(this.capability);
  final String capability;
}
final class UploadTooLarge extends Failure { const UploadTooLarge(); }
final class UnsupportedValue extends Failure {
  const UnsupportedValue(this.field, this.value);
  final String field;
  final Object? value;
}
```

## 2. API client

The generated client is wrapped, never used directly by repositories.

```text
lib/core/network/
  generated/          output of openapi_generator, never edited
  api_client.dart     typed facade used by repositories
  api_config.dart     base URLs, timeouts, protocol version
```

```dart
class ApiConfig {
  const ApiConfig({
    required this.endpoints,
    this.connectTimeout = const Duration(seconds: 10),
    this.requestTimeout = const Duration(seconds: 30),
    this.uploadTimeout = const Duration(minutes: 2),
    this.protocolVersion = 1,
  });

  final List<Uri> endpoints;
  final Duration connectTimeout;
  final Duration requestTimeout;
  final Duration uploadTimeout;
  final int protocolVersion;
}

class ApiClient {
  ApiClient({
    required ApiConfig config,
    required TokenProvider tokens,
    required EndpointSelector endpoints,
    required RetryPolicy retry,
    required Diagnostics diagnostics,
    http.Client? transport,
  });

  Future<Result<T>> get<T>(ApiRequest<T> request);
  Future<Result<T>> post<T>(ApiRequest<T> request);
  Future<Result<T>> put<T>(ApiRequest<T> request);
  Future<Result<T>> patch<T>(ApiRequest<T> request);
  Future<Result<void>> delete(ApiRequest<void> request);
  Stream<SseEvent> stream(SseRequest request);
}
```

`ApiRequest<T>` carries:

```dart
class ApiRequest<T> {
  const ApiRequest({
    required this.path,
    required this.decode,
    this.query,
    this.body,
    this.headers,
    this.idempotencyKey,
    this.requiresAuth = true,
    this.timeout,
    this.cachePolicy = CachePolicy.networkOnly,
  });

  final String path;
  final T Function(Map<String, dynamic>) decode;
  final Map<String, String?>? query;
  final Map<String, Object?>? body;
  final Map<String, String>? headers;
  final String? idempotencyKey;
  final bool requiresAuth;
  final Duration? timeout;
  final CachePolicy cachePolicy;
}
```

### Endpoint selector

```dart
class EndpointSelector {
  EndpointSelector({
    required List<Uri> endpoints,
    required EndpointProbe probe,
  });

  Uri get selected;
  Future<Uri> ensureHealthy();
  void markSuccess(Uri endpoint);
  void markFailure(Uri endpoint, Failure failure);
  void reset();
}

abstract interface class EndpointProbe {
  Future<bool> isHealthy(Uri endpoint, Duration timeout);
}
```

Rules:

- selection never changes on `4xx`;
- failover happens on transport errors and `5xx`;
- the failed endpoint is deprioritized for a cooldown, not removed;
- selection is session-scoped and reset on logout or server change.

### Retry policy

```dart
class RetryPolicy {
  const RetryPolicy({
    this.maxAttempts = 3,
    this.initialDelay = const Duration(milliseconds: 300),
    this.maxDelay = const Duration(seconds: 8),
    this.jitter = 0.2,
  });

  bool canRetry(ApiRequest<Object?> request, Failure failure, int attempt);
  Duration delayFor(int attempt, {Duration? retryAfter});
}
```

Only idempotent requests retry automatically. A `POST` retries only when it
carries an `Idempotency-Key`.

### SSE client

```dart
class SseEvent {
  const SseEvent({
    required this.id,
    required this.event,
    required this.data,
    required this.receivedAt,
  });

  final String? id;
  final String event;
  final Map<String, dynamic> data;
  final DateTime receivedAt;
}

class SseClient {
  SseClient({
    required http.Client transport,
    required EndpointSelector endpoints,
    required TokenProvider tokens,
    this.heartbeatTimeout = const Duration(seconds: 45),
  });

  Stream<SseEvent> connect(
    String path, {
    String? lastEventId,
    Map<String, String>? headers,
  });
}
```

`SseClient`:

- parses `id:`, `event:`, `data:` frames with correct multi-line `data`;
- ignores `: heartbeat` comments on the wire while resetting the idle timer;
- emits `heartbeat` events to the consumer so it can update connection state;
- terminates the stream on the terminal event or transport close;
- never emits duplicate event ids;
- applies the same endpoint failover as `ApiClient`.

## 3. Session and authentication

```text
lib/features/auth/
  domain/
    session.dart
    session_repository.dart
  application/
    session_controller.dart
    lock_controller.dart
  data/
    session_repository_impl.dart
    token_store.dart
```

```dart
class Session {
  const Session({
    required this.userId,
    required this.publicId,
    required this.username,
    required this.roles,
    required this.organizationIds,
    required this.expiresAt,
  });

  final int userId;
  final String publicId;
  final String username;
  final Set<String> roles;
  final List<String> organizationIds;
  final DateTime expiresAt;

  bool get isAdmin => roles.contains('admin');
}

abstract interface class SessionRepository {
  Future<Result<Session>> login(String username, String password, String deviceName);
  Future<Result<Session>> restore();
  Future<Result<void>> logout();
  Future<Result<Session>> refresh();
}

abstract interface class TokenProvider {
  String? get token;
  Future<void> set(String token);
  Future<void> clear();
}
```

Tokens are written only through `TokenStore`, which wraps
`flutter_secure_storage`. On web, `TokenStore` uses an in-memory token plus a
short-lived secure cookie strategy and never `localStorage`.

## 4. Bootstrap

```dart
class Bootstrap {
  const Bootstrap({
    required this.server,
    required this.session,
    required this.organization,
    required this.agents,
    required this.workspaces,
    required this.models,
    required this.capabilities,
  });

  final ServerInfo server;
  final Session session;
  final OrganizationSummary? organization;
  final List<AgentSummary> agents;
  final List<WorkspaceSummary> workspaces;
  final ModelCatalog models;
  final Capabilities capabilities;
}

class Capabilities {
  const Capabilities({
    required this.chat,
    required this.devEnvironment,
    required this.knowledge,
    required this.devices,
    required this.admin,
    required this.uploads,
    required this.notifications,
  });

  final bool chat;
  final bool devEnvironment;
  final bool knowledge;
  final bool devices;
  final bool admin;
  final bool uploads;
  final bool notifications;

  factory Capabilities.fromJson(Map<String, dynamic> json);
  bool isEnabled(String id);
}
```

`BootstrapController` exposes `AsyncValue<Bootstrap>` and refreshes on login,
role change, server change, explicit pull-to-refresh and protocol-mismatch
recovery. A missing capability disables its module; it never crashes the shell.

## 5. Chat

```text
lib/features/chat/
  domain/
    conversation.dart
    message.dart
    attachment.dart
    chat_repository.dart
  application/
    chat_controller.dart
    chat_state.dart
    chat_reducer.dart
    conversation_list_controller.dart
  data/
    chat_repository_impl.dart
    conversation_dao.dart
    message_dao.dart
  presentation/
    chat_page.dart
    chat_composer.dart
    message_bubble.dart
    markdown_body.dart
    conversation_drawer.dart
```

### Domain types

```dart
class Conversation {
  const Conversation({
    required this.id,
    required this.agentId,
    required this.title,
    required this.updatedAt,
    this.workspaceId,
    this.lastMessagePreview,
    this.archived = false,
  });

  final String id;
  final String agentId;
  final String title;
  final DateTime updatedAt;
  final String? workspaceId;
  final String? lastMessagePreview;
  final bool archived;
}

class Message {
  const Message({
    required this.id,
    required this.conversationId,
    required this.role,
    required this.content,
    required this.createdAt,
    this.runId,
    this.attachments = const [],
    this.state = MessageState.sent,
  });

  final String id;
  final String conversationId;
  final MessageRole role;
  final String content;
  final DateTime createdAt;
  final String? runId;
  final List<Attachment> attachments;
  final MessageState state;
}

enum MessageRole { user, assistant, system, tool }

enum MessageState { draft, sending, sent, streaming, failed }
```

### Controller state

```dart
class ChatState {
  const ChatState({
    required this.conversationId,
    required this.messages,
    required this.streamState,
    this.activeRunId,
    this.pendingApproval,
    this.nextCursor,
    this.hasMore = false,
    this.draft = '',
    this.error,
  });

  final String conversationId;
  final List<Message> messages;
  final StreamState streamState;
  final String? activeRunId;
  final Approval? pendingApproval;
  final String? nextCursor;
  final bool hasMore;
  final String draft;
  final Failure? error;
}

enum StreamState {
  idle,
  connecting,
  streaming,
  reconnecting,
  finished,
  failed,
}
```

### Repository

```dart
abstract interface class ChatRepository {
  Future<Result<Page<Conversation>>> conversations({String? cursor, int limit = 30});
  Future<Result<Conversation>> createConversation(String agentId, {String? title});
  Future<Result<Conversation>> renameConversation(String id, String title);
  Future<Result<void>> deleteConversation(String id);

  Future<Result<Page<Message>>> messages(String conversationId, {String? cursor, int limit = 50});
  Future<Result<SendReceipt>> sendMessage(
    String conversationId, {
    required String content,
    required String idempotencyKey,
    List<String> attachmentIds = const [],
    String? workspaceId,
  });

  Future<Result<Run>> run(String runId);
  Future<Result<Page<RunEvent>>> timeline(String runId, {String? cursor});
  Future<Result<void>> cancelRun(String runId);
  Stream<RunEvent> streamRun(String runId, {String? lastEventId});
}
```

### Reducer

```dart
class ChatReducer {
  const ChatReducer();

  ChatState reduce(ChatState state, RunEvent event);
}
```

`ChatReducer` is a pure function of state and event. It has no I/O, no clocks
and no randomness, so every branch is unit tested with fixture events. Message
identity is the server id. A repeated id updates in place; it never appends a
duplicate.

## 6. Runs and approvals

```dart
abstract interface class RunRepository {
  Future<Result<Page<Run>>> runs({
    String? agentId,
    RunStatus? status,
    DateTime? from,
    DateTime? to,
    String? cursor,
    int limit = 30,
  });
  Future<Result<Run>> run(String runId);
  Future<Result<Page<RunEvent>>> timeline(String runId, {String? cursor});
  Future<Result<void>> cancel(String runId);
  Future<Result<void>> resume(String runId);
}

abstract interface class ApprovalRepository {
  Future<Result<Page<Approval>>> pending({String? cursor, int limit = 30});
  Future<Result<Approval>> approve(String id, {String? scope, int? ttlMinutes});
  Future<Result<Approval>> deny(String id, {String? reason});
}
```

`ApprovalsController` keeps a global count provider for the badge and a scoped
list provider per screen. Approving removes the item optimistically only after
the server confirms; a failed approval restores the item with an error.

## 7. Workspaces and environment

```text
lib/features/workspaces/
  domain/
    workspace.dart
    environment.dart
    snapshot.dart
    workspace_repository.dart
    environment_repository.dart
  application/
    workspace_controller.dart
    environment_controller.dart
    file_tree_controller.dart
    terminal_controller.dart
  data/
    workspace_repository_impl.dart
    environment_repository_impl.dart
    workspace_dao.dart
```

```dart
class Workspace {
  const Workspace({
    required this.id,
    required this.name,
    required this.ownerUserId,
    required this.usage,
    required this.environment,
    this.organizationId,
  });

  final String id;
  final String name;
  final int ownerUserId;
  final WorkspaceUsage usage;
  final EnvironmentStatus environment;
  final String? organizationId;
}

class EnvironmentStatus {
  const EnvironmentStatus({
    required this.state,
    required this.image,
    required this.networkEnabled,
    this.startedAt,
    this.lastError,
  });

  final EnvironmentState state;
  final String image;
  final bool networkEnabled;
  final DateTime? startedAt;
  final String? lastError;
}

enum EnvironmentState { running, stopped, starting, stopping, unavailable }
```

```dart
abstract interface class WorkspaceRepository {
  Future<Result<Page<Workspace>>> list({String? cursor, int limit = 30});
  Future<Result<Workspace>> create(String name, {String? organizationId});
  Future<Result<Workspace>> rename(String id, String name);
  Future<Result<void>> delete(String id);
  Future<Result<Page<FileEntry>>> files(String id, {String path = '', String? cursor});
  Future<Result<FileContent>> readFile(String id, String path, {int? maxBytes});
  Future<Result<void>> writeFile(String id, String path, String content);
  Future<Result<void>> deleteFile(String id, String path);
}

abstract interface class EnvironmentRepository {
  Future<Result<EnvironmentStatus>> start(String workspaceId);
  Future<Result<EnvironmentStatus>> stop(String workspaceId);
  Future<Result<EnvironmentStatus>> reset(String workspaceId);
  Future<Result<JobHandle>> exec(String workspaceId, String command, {int? timeoutSeconds});
  Stream<JobEvent> streamJob(String workspaceId, String jobId);
  Future<Result<void>> cancelJob(String workspaceId, String jobId);
  Future<Result<Page<Snapshot>>> snapshots(String workspaceId, {String? cursor});
  Future<Result<Snapshot>> createSnapshot(String workspaceId, String label);
  Future<Result<void>> restoreSnapshot(String workspaceId, String snapshotId);
  Future<Result<void>> deleteSnapshot(String workspaceId, String snapshotId);
}
```

### Terminal controller

```dart
class TerminalState {
  const TerminalState({
    required this.lines,
    required this.running,
    this.exitCode,
    this.truncated = false,
    this.error,
  });

  final List<TerminalLine> lines;
  final bool running;
  final int? exitCode;
  final bool truncated;
  final Failure? error;
}

class TerminalController {
  TerminalController({
    required EnvironmentRepository environments,
    this.maxBufferedBytes = 256 * 1024,
  });

  Future<void> run(String command, {int? timeoutSeconds});
  Future<void> cancel();
  void clear();
}
```

Output accumulation keeps the newest output in view and evicts the oldest by
byte budget. `dev.reset` and snapshot restore always require an explicit
confirmation dialog before the request is sent.

## 8. Knowledge

```dart
class KnowledgeItem {
  const KnowledgeItem({
    required this.id,
    required this.title,
    required this.excerpt,
    required this.scope,
    required this.kind,
    required this.status,
    required this.updatedAt,
    this.score,
  });

  final String id;
  final String title;
  final String excerpt;
  final String scope;
  final String kind;
  final String status;
  final DateTime updatedAt;
  final double? score;
}

abstract interface class KnowledgeRepository {
  Future<Result<Page<KnowledgeItem>>> search({
    required String query,
    Set<String>? scopes,
    Set<String>? kinds,
    String? cursor,
    int limit = 20,
  });
  Future<Result<Page<KnowledgeItem>>> items({
    String? scope,
    String? kind,
    String? status,
    String? cursor,
    int limit = 30,
  });
  Future<Result<KnowledgeItem>> create(KnowledgeDraft draft);
  Future<Result<KnowledgeItem>> update(String id, String content, {String? note});
  Future<Result<void>> deprecate(String id);
  Future<Result<Page<Revision>>> revisions(String id, {String? cursor});
  Future<Result<KnowledgeItem>> rollback(String id, int version);
  Future<Result<void>> feedback(String id, {required bool useful, bool? muted});
}
```

Search is debounced by 250 milliseconds and cancelled when a newer query
arrives. Results are cached by `(query, scopes, kinds)` for the session and
invalidated on write.

## 9. Devices

```dart
abstract interface class DeviceRepository {
  Future<Result<Page<DeviceSummary>>> devices({String? cursor, int limit = 30});
  Future<Result<DeviceDetail>> device(String id);
  Future<Result<DeviceDetail>> rename(String id, String name);
  Future<Result<void>> revoke(String id);
  Future<Result<DeviceInsights>> insights(String id, {int days = 7});
  Future<Result<DeviceConsent>> consent(String id);
  Future<Result<DeviceConsent>> updateConsent(String id, DeviceConsent consent);
  Future<Result<Page<DeviceCommand>>> commands(String id, {String? cursor});
  Future<Result<DeviceCommand>> sendCommand(String id, String command);
  Future<Result<PairingSession>> createPairing();
  Future<Result<DeviceCredential>> claimPairing(String code, DeviceMetadata metadata);
}
```

Device telemetry ingestion uses a separate outbox-backed path. The client
batches events, persists them before sending, and retries with capped
exponential backoff. Collection is gated by per-signal consent and an explicit
global switch.

## 10. Local database

Drift schema, versioned with additive migrations.

```text
conversations(id, server_id, user_id, agent_id, title, updated_at, archived)
messages(id, server_id, user_id, conversation_id, role, content, created_at,
         run_id, state, sort_key)
runs(id, server_id, user_id, agent_id, conversation_id, status, started_at,
     finished_at, payload)
workspaces(id, server_id, user_id, name, environment_state, usage_bytes,
           updated_at)
knowledge_items(id, server_id, user_id, title, excerpt, scope, kind, status,
                updated_at, score)
devices(id, server_id, user_id, name, platform, status, last_seen, payload)
drafts(id, server_id, user_id, conversation_id, agent_id, content, updated_at)
pending_uploads(id, server_id, user_id, local_path, size_bytes, state)
diagnostics(id, occurred_at, kind, endpoint, status, duration_ms, correlation_id)
```

Rules:

- every table carries `server_id` and `user_id`;
- primary keys are server ids plus scope;
- `sort_key` is a monotonic value for stable message ordering under equal
  timestamps;
- migrations are additive and forward-only within a schema version;
- a failed migration falls back to a fresh cache without touching secure
  storage;
- cache eviction runs on launch and on low-memory signals.

## 11. Uploads

```dart
class UploadManager {
  UploadManager({
    required GeneratedApiClient api,
    required UploadDao dao,
    required FileOpener opener,
    this.maxBytes = 50 * 1024 * 1024,
    this.chunkBytes = 4 * 1024 * 1024,
  });

  Future<Result<UploadHandle>> begin(FileSelection selection);
  Stream<UploadProgress> progress(String uploadId);
  Future<Result<UploadResult>> complete(String uploadId);
  Future<void> cancel(String uploadId);
}
```

Uploads validate type and size before transfer, resume from the last completed
chunk, and never hold the whole file in memory. The UI shows progress per item
and allows cancellation without corrupting other uploads.

## 12. Diagnostics

```dart
class Diagnostics {
  Diagnostics({required DiagnosticsDao dao, required Redactor redactor});

  void recordRequest({
    required String method,
    required String path,
    required int status,
    required Duration duration,
    String? correlationId,
  });

  void recordError(Failure failure);
  Future<File> exportRedacted();
  Future<void> clear();
}
```

Diagnostics are opt-in. The redactor removes tokens, cookies, file contents,
tool arguments and any field named in the server's secret marker list. Exports
are local files shared only by explicit user action.

## 13. Class interaction summary

```text
Widget -> Controller -> Repository interface -> Repository impl
                                       |-> GeneratedApiClient
                                       |-> Dao (Drift)
                                       |-> SecureStorage
                                       |-> UploadManager
Controller -> Reducer (pure) -> State -> Widget
Repository impl -> ApiClient -> EndpointSelector -> RetryPolicy
ApiClient -> AuthInterceptor -> TokenProvider
Stream -> SseClient -> SseParser -> typed RunEvent -> Reducer
```

No widget performs I/O. No controller performs HTTP directly. No repository
knows about widgets. No generated file is edited.
