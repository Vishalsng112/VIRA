# Client Security Review

Status: Phase 6 review baseline.

## 1. Boundary

The client talks only to the frozen public contract:

```text
/app/v1/*      client API
/admin/v1/*    administrator API, role and capability gated
```

It never calls:

```text
/api/v1/tools/*
/api/v1/llm/*
/api/v1/operations/*
/api/v1/plugins/*
/api/v1/models/providers
/api/v1/system/*
```

The server remains the policy authority. Client-side gating is a usability
control, not an authorization decision.

## 2. Authentication

| Control | Status |
|---|---|
| Bearer token sent only to the configured client API base URL | done |
| Browser cookie accepted only by the bundled console | done |
| Token stored in platform secure storage | done |
| Token cleared on logout, revocation or account deletion | done |
| 401 locks the app and clears the token | done |
| No token in logs, diagnostics or crash reports | done |
| Refresh rotation | not implemented in v1 |

## 3. Transport

| Control | Status |
|---|---|
| HTTPS supported for every endpoint | done |
| Endpoint URL normalized and validated | done |
| Health probe before login | done |
| TLS pinning | not implemented |
| Certificate validation | platform default |

TLS pinning is an additive future feature; it must not weaken default
validation.

## 4. Deep links

| Control | Status |
|---|---|
| Only `vira://` scheme is accepted | done |
| Chat, run, workspace, device and knowledge routes | done |
| Unknown schemes and hosts return null | done |
| Routes validated before navigation | done |
| Arbitrary external URL navigation | rejected |

## 5. Authorization

| Control | Status |
|---|---|
| Admin tab and route hidden without role and capability | done |
| Server rejects non-admin admin calls | server tests |
| Generic tool execution never exposed | contract excludes it |
| Destructive workspace actions require confirmation | done |
| Account deletion requires confirmation | done |

## 6. Local data

| Control | Status |
|---|---|
| Cache scoped by server and user | design; cache store added per feature |
| Drafts persisted per conversation | done |
| Draft cache eviction removes least recently used entries | done |
| Cache clearing keeps credentials but removes drafts | done |
| Device credential isolated in secure storage | done |
| Secure storage cleared on revocation | done |

## 7. Diagnostics and privacy

| Control | Status |
|---|---|
| Diagnostics opt-in | done |
| Diagnostics content excludes tokens, passwords and file content | policy |
| Account export is explicit user action | done |
| Notification preferences are local | done |
| No advertising identifiers or hidden telemetry | done |

## 8. Uploads

| Control | Status |
|---|---|
| Upload uses authenticated multipart request | done |
| Size and type limits enforced by server | server policy |
| Client shows upload result and errors | done |
| Resumable upload | not implemented |

## 9. Dependencies

| Control | Status |
|---|---|
| Flutter secure storage for secrets | done |
| Pinned dependency ranges in `pubspec.yaml` | done |
| Generated API code not hand-edited | done |
| Dependency review per release | release checklist |

## 10. Known gaps

- TLS pinning is not implemented.
- Token refresh does not rotate tokens.
- Web builds rely on short-lived sessions rather than long-lived local tokens.
- Message idempotency keys are accepted but not deduplicated by the server yet.
- Uploads are not resumable.
- Native push payload handling is not part of the current client phases.

Each gap is tracked in the delivery plan or the server contract. None bypasses
server-side authorization.

## 11. Evidence

```text
vira_client/test/accessibility_test.dart
vira_client/test/offline_banner_test.dart
vira_client/test/cache_eviction_test.dart
vira_client/test/phase1_integration_test.dart
vira_client/test/phase5_flow_test.dart
vira_server/tests/test_client_api_contract.py
vira_server/tests/test_client_api_sse.py
```
