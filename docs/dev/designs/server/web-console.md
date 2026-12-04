# VIRA Server web console design

The console is a first-party client of the `vira_server` HTTP API. It should
optimize for daily operator work: conversations, agents, tools, knowledge,
automation, devices, permissions, integrations and operations.

## Capability inventory

The current API exposes enough to build the following product surfaces.

| Surface | API groups | What the console can do |
|---|---|---|
| Overview | system, devices, knowledge, runs, tools, operations | health, fleet, knowledge health, run metrics, tool usage, alerts, jobs and recent activity |
| Chat | conversations, chat, runs, approvals | create/resume conversations, stream replies, inspect timelines, cancel/resume runs, answer approvals, todos and questions |
| Agents | agents, profiles, prompt versions, lessons, schedules | browse/create/edit/delete agents, activate prompt revisions, run agents, manage schedules and lessons |
| Tools | tools, schemas, calls, usage, sandboxes | search/describe tools, invoke and batch invoke, inspect schemas, audit calls, run sandbox jobs |
| Knowledge | knowledge, memories, RAG, embeddings | search/write, correct/rollback/supersede, feedback, promotion, document upload, memory compaction, embedding export/import |
| Automation | workflows, schedules, jobs, outbox | workflow progress, schedule pause/run/resume, jobs, outbox and broker state |
| Devices | devices, consent, commands, insights, push, pairing | fleet overview, device detail, access grants, consent, commands, insights, trends, push tokens, pairing QR |
| Access | permissions, grants, approvals, policy rules | review/revoke grants, approve/deny tools, explain and edit policy rules |
| Integrations | models, LLM usage, plugins, generated artifacts, updates | provider selection, usage, plugin lifecycle, artifact approval/execution, update checks |
| MCP | MCP servers, tools, policies | register/connect/refresh servers, browse tools, manage tool policies |
| Workspaces | workspaces, files, grants, storage | browse files, edit text, search/glob, manage workspace grants, upload/download objects |
| Administration | admin users, audit, organizations, family | user lifecycle, recovery codes, audit export, organizations, households and notebooks |
| Account | auth, account | profile, password, session revocation, export and delete |
| API Explorer | openapi | browse all routes and invoke safe read endpoints from the console |

## Information architecture

```text
Overview
Chat
Agents
Tools
Knowledge
Automations
Devices
Access
Integrations
Workspaces
Operations
Administration
Settings
API Explorer
```

Admin-only surfaces are hidden for non-admin users.

## Maturity phases

### Phase 1 — visibility

- overview dashboard with health, fleet, knowledge, runs, tools and alerts
- integrations surface for MCP, plugins, artifacts, LLM usage and updates
- consistent empty/loading/error states and cross-links

### Phase 2 — authoring — implemented

- agent profile editor with tool picker and prompt history diff
- workspace file browser and editor
- device detail with consent, commands, push and trend controls
- MCP server form and policy editor
- generated artifact builder

### Phase 3 — operations — implemented

- run inspector with timeline filtering and approvals
- schedule builder and workflow controls
- backup/restore and maintenance controls
- audit explorer and export
- API explorer generated from `/openapi.json`

### Phase 4 — scale — in progress

Administration is implemented: users, roles, status, recovery codes,
organizations, members, households, members and notebooks.

Account and notifications are implemented: password change, session revocation,
account export, account deletion, notification inbox, creation and read state.

Advanced knowledge editing is implemented: scoped writes, corrections, feedback,
promotion, superseding, revision history, rollback, file upload, memory
compaction and summarization.

Workspace grants and storage browsing are implemented: create/list files, edit,
delete, search, read/write grants, object upload, metadata, download, delete and
storage health.

Model and provider management is implemented: active model, provider, context
window, availability, and switching the active model from Settings.

Device pairing and access administration are implemented: pairing codes, QR
rendering, claim flow, access providers, device grants, grant revocation and
device revocation.

API Explorer request execution is implemented: path/query parameters, JSON body,
mutation confirmation, response status, timing and pretty response viewer.

Organization switching and role administration are implemented: active
organization selector, organization context propagation to chat, knowledge and
workspace creation, member role updates and member removal.

Global search is implemented across agents, tools, knowledge, devices,
conversations, workspaces, runs and workflows, with keyboard navigation in the
command palette.

Provider configuration editing is implemented: runtime provider updates and YAML
persistence. Chat attachments are supported end-to-end. Notification unread
badges and delivery history are shown. Storage and workspace quotas and usage are
reported. Audit views can be saved locally and exported as JSON or CSV.

Permissions, approvals, policy rules and policy checks are implemented. Tools can
be inspected, invoked and audited. Workflows can be created. MCP and plugin
management, artifact execution, runtime metrics and log viewing are implemented.

- multi-organization switcher
- role and household administration
- storage browser
- keyboard-first command palette with global search
- responsive and accessible audit

## API compatibility rule

The console may use compatibility wrappers in `vira_server/api/routes/web_compat.py`
where the product needs a different shape from the public API. Public endpoints
remain stable and are tested separately.


## Visual system

The console uses a shared visual system:

- consistent 12-column page grid and 20px rhythm;
- unified cards, panels, toolbars, tabs and form controls;
- five-card overview grid with responsive breakpoints;
- readable table spacing and sticky visual hierarchy;
- aligned checkbox and form controls;
- full-width runtime and provider settings panels;
- consistent chat, inspector and composer sizing;
- light and dark themes based on the same tokens.

## Chat workspace

The chat page provides a full-height three-column workspace:

- collapsible conversation history that gives the message column the full width
  when collapsed;
- a clear-all control and per-conversation delete action;
- visible separators between conversations;
- run separators in the inspector so earlier runs remain readable when a new
  message starts a second run;
- message-list scrolling isolated from the page scroll position.
