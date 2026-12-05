# Functional Requirements

## 1. Personas

| Persona | Primary needs |
|---|---|
| Owner administrator | Run the server, manage users, inspect operations, approve risky work |
| Developer user | Chat with agents, work in workspaces, run commands, review tool output |
| Knowledge user | Search and curate personal and organization knowledge |
| Companion user | Pair a device, view device health, manage consent and insights |
| Guest or restricted user | Use only the surfaces granted by the server |

## 2. Onboarding and identity

| ID | Requirement | Priority |
|---|---|---|
| FR-AUTH-01 | Enter a server URL and validate reachability, protocol version and TLS fingerprint before login. | Must |
| FR-AUTH-02 | Log in with username and password and store the returned bearer token in secure storage. | Must |
| FR-AUTH-03 | Restore a session on launch, validate it with `/app/v1/auth/me`, and open the app without retyping credentials. | Must |
| FR-AUTH-04 | Log out locally and revoke the server session. | Must |
| FR-AUTH-05 | Show a clear locked state when the session expires, is revoked, or the user is disabled. | Must |
| FR-AUTH-06 | Support optional biometric or device-PIN app lock. | Should |
| FR-AUTH-07 | Pair the app as a device using a QR code or short pairing code. | Must |
| FR-AUTH-08 | Store device credentials only in secure storage and never in logs or analytics. | Must |
| FR-AUTH-09 | Allow re-authentication without losing locally cached conversation history. | Must |
| FR-AUTH-10 | Display the active server, user, role and connection state at all times. | Should |

## 3. Server connection and bootstrap

| ID | Requirement | Priority |
|---|---|---|
| FR-BOOT-01 | Support LAN, VPN, Tailscale and public tunnel endpoints with automatic reachability selection. | Must |
| FR-BOOT-02 | Persist an ordered endpoint list and fall back to the next endpoint on failure. | Must |
| FR-BOOT-03 | Fetch a single bootstrap payload containing user, roles, agents, workspaces, model catalog and feature flags. | Must |
| FR-BOOT-04 | Re-bootstrap after login, server upgrade, role change or reconnect. | Must |
| FR-BOOT-05 | Degrade individual features when a capability flag is disabled instead of failing the app. | Must |
| FR-BOOT-06 | Show latency, last error and TLS status for each endpoint in diagnostics. | Should |

## 4. Chat and agents

| ID | Requirement | Priority |
|---|---|---|
| FR-CHAT-01 | List available agents grouped by primary and subagent, respecting ownership and role visibility. | Must |
| FR-CHAT-02 | Create, rename, archive and delete conversations. | Must |
| FR-CHAT-03 | Send a message with optional workspace and organization context. | Must |
| FR-CHAT-04 | Stream run progress through SSE, including status, assistant text, tool calls, tool results and completion. | Must |
| FR-CHAT-05 | Render multi-step tool activity in a collapsible timeline. | Must |
| FR-CHAT-06 | Show and resolve pending approvals without leaving the conversation. | Must |
| FR-CHAT-07 | Cancel a running agent and show the cancelled state. | Must |
| FR-CHAT-08 | Resume or retry a failed or partial run when the server exposes that capability. | Must |
| FR-CHAT-09 | Preserve drafts per conversation and per agent. | Must |
| FR-CHAT-10 | Load older messages with cursor pagination and keep scroll position stable. | Must |
| FR-CHAT-11 | Show token usage, model, provider and duration for each run. | Should |
| FR-CHAT-12 | Attach files to a message with upload progress and cancellation. | Should |
| FR-CHAT-13 | Show a clear offline banner and queue messages only when the server contract supports queued sends. | Must |
| FR-CHAT-14 | Deep-link from a notification to the exact conversation and run. | Must |
| FR-CHAT-15 | Render Markdown with code blocks, links and tables without executing remote content. | Must |

## 5. Runs, tools and approvals

| ID | Requirement | Priority |
|---|---|---|
| FR-RUN-01 | List recent runs with status, agent, conversation and duration. | Must |
| FR-RUN-02 | Open a run detail with timeline, inputs, outputs, checkpoints and errors. | Must |
| FR-RUN-03 | Display tool name, arguments, result, truncation and error for every tool call. | Must |
| FR-RUN-04 | Show approvals with redacted arguments and approve or deny them. | Must |
| FR-RUN-05 | Undo reversible tool effects where the server advertises an undo action. | Should |
| FR-RUN-06 | Render run state changes live while a run is active. | Must |
| FR-RUN-07 | Filter runs by agent, status and date. | Should |
| FR-RUN-08 | Export a run transcript as Markdown or JSON. | Could |

## 6. Workspaces and development environment

| ID | Requirement | Priority |
|---|---|---|
| FR-WS-01 | List, create, rename and delete workspaces. | Must |
| FR-WS-02 | Show workspace usage, quota, owner and grants. | Must |
| FR-WS-03 | Browse the workspace tree and open files with syntax-highlighted read-only or editable views. | Must |
| FR-WS-04 | Create, rename, write and delete files through the environment API. | Must |
| FR-WS-05 | Show environment status: running, stopped, starting, unavailable. | Must |
| FR-WS-06 | Start, stop and reset the environment. | Must |
| FR-WS-07 | Run commands with streamed stdout and stderr, exit code, duration and truncation state. | Must |
| FR-WS-08 | Support long-running commands in the background with a jobs list and cancellation. | Must |
| FR-WS-09 | Create, list and restore workspace snapshots. | Must |
| FR-WS-10 | Warn before destructive commands such as reset or restore. | Must |
| FR-WS-11 | Show network policy and whether package installation is allowed. | Should |
| FR-WS-12 | Keep the workspace file tree usable when the environment container is stopped. | Must |
| FR-WS-13 | Show upload and download progress for workspace files. | Should |
| FR-WS-14 | Provide an integrated terminal that survives tab switches but not app termination. | Should |

## 7. Knowledge and documents

| ID | Requirement | Priority |
|---|---|---|
| FR-KB-01 | Search knowledge, memories and documents with a single query. | Must |
| FR-KB-02 | Show result origin, scope, title, excerpt, confidence and score. | Must |
| FR-KB-03 | List, filter and open knowledge items by scope, kind and status. | Must |
| FR-KB-04 | Create, correct and deprecate knowledge items permitted by the user's role. | Must |
| FR-KB-05 | Show revision history and restore a previous revision. | Must |
| FR-KB-06 | Submit useful or muted feedback for a knowledge item. | Should |
| FR-KB-07 | Upload and index documents with progress and error reporting. | Must |
| FR-KB-08 | List documents with version, chunk count and indexing status. | Must |
| FR-KB-09 | Delete documents and knowledge items with confirmation. | Must |
| FR-KB-10 | Show retrieval health, embedding model, dimensions and latency to administrators. | Should |
| FR-KB-11 | Show embedding inventory, stale vectors and reindex status to administrators. | Should |
| FR-KB-12 | Run and inspect golden-query evaluation from the administrator surface. | Could |

## 8. Devices and companion

| ID | Requirement | Priority |
|---|---|---|
| FR-DEV-01 | List owned devices with platform, status, last seen and capabilities. | Must |
| FR-DEV-02 | Pair a new device through QR or code and show the one-time credential result. | Must |
| FR-DEV-03 | Rename, revoke and inspect a device. | Must |
| FR-DEV-04 | Show device health, battery, storage, memory, network and thermal state. | Must |
| FR-DEV-05 | Show device insights and trends with date range selection. | Should |
| FR-DEV-06 | Manage consent per signal and show the current collection state. | Must |
| FR-DEV-07 | Send and track device commands with acknowledgement state. | Should |
| FR-DEV-08 | Show push token and delivery status to administrators. | Should |
| FR-DEV-09 | Continue local collection and queue events while offline. | Must |

## 9. Notifications, inbox and approvals

| ID | Requirement | Priority |
|---|---|---|
| FR-NOT-01 | Show an in-app notification inbox with read and unread state. | Must |
| FR-NOT-02 | Receive a content-free wake-up push and refresh affected data. | Should |
| FR-NOT-03 | Show pending approvals in a global badge and an approvals screen. | Must |
| FR-NOT-04 | Deep-link notifications to the relevant conversation, run, device or knowledge item. | Must |
| FR-NOT-05 | Allow per-category notification preferences. | Should |
| FR-NOT-06 | Show agent inbox messages with sender, recipient, status and timestamps. | Should |

## 10. Account, privacy and settings

| ID | Requirement | Priority |
|---|---|---|
| FR-SET-01 | Change password and revoke all sessions. | Must |
| FR-SET-02 | Export account data and delete the account with confirmation. | Should |
| FR-SET-03 | Choose system, light or dark theme and a text scale. | Must |
| FR-SET-04 | Select the active model when the server permits model switching. | Should |
| FR-SET-05 | Show provider and model status without exposing API keys. | Must |
| FR-SET-06 | Configure endpoints, TLS verification and connection timeout. | Must |
| FR-SET-07 | Enable local diagnostics and export redacted logs. | Should |
| FR-SET-08 | Explain what is stored locally and what is sent to the server. | Must |
| FR-SET-09 | Clear cache and drafts without deleting server data. | Must |
| FR-SET-10 | Show app version, server version, protocol version and build channel. | Must |

## 11. Administration

| ID | Requirement | Priority |
|---|---|---|
| FR-ADM-01 | List, create, disable and update users. | Must |
| FR-ADM-02 | Reset passwords and issue recovery codes. | Must |
| FR-ADM-03 | List organizations, members and roles. | Must |
| FR-ADM-04 | Inspect server health, jobs, outbox and alerts. | Should |
| FR-ADM-05 | Inspect audit events. | Should |
| FR-ADM-06 | Manage plugins, generated artifacts and model providers. | Could |
| FR-ADM-07 | All administrator actions require the administrator role server-side. | Must |

## 12. Offline and local state

| ID | Requirement | Priority |
|---|---|---|
| FR-OFF-01 | Chat history, knowledge cache, device cache and workspace metadata remain readable offline. | Must |
| FR-OFF-02 | New server-changing actions are disabled or explicitly queued when offline. | Must |
| FR-OFF-03 | Drafts and unsent messages survive app restart. | Must |
| FR-OFF-04 | Pending local state is visible per item. | Must |
| FR-OFF-05 | Cache eviction is bounded and never removes secure credentials. | Must |
| FR-OFF-06 | Reconnect resubscribes to active streams or reloads their final state. | Must |

## 13. Accessibility and internationalization

| ID | Requirement | Priority |
|---|---|---|
| FR-A11Y-01 | All interactive controls have semantic labels and support screen readers. | Must |
| FR-A11Y-02 | Text scaling up to 200 percent does not clip critical controls. | Must |
| FR-A11Y-03 | Focus order and keyboard navigation work on desktop and web. | Must |
| FR-A11Y-04 | Color is never the only carrier of status. | Must |
| FR-I18N-01 | English ships first with all strings externalized. | Must |
| FR-I18N-02 | Hindi and Odia can be added without code changes. | Should |
| FR-I18N-03 | Dates, numbers and time zones use locale-aware formatting. | Must |

## 14. Requirement traceability

Each implementation ticket references one or more requirement IDs. A feature is
accepted only when its tests, API contract and error states are covered. No
requirement is implemented twice in different features; shared behavior belongs
in `core`.
