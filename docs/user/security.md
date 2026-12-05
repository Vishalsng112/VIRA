# Security and privacy overview

VIRA is local-first by design, but “local” is not a complete security model. This
page describes what is implemented, what it protects, and where the limits are.

For reporting a vulnerability, see [SECURITY.md](https://github.com/Vishalsng112/VIRA/blob/main/.github/SECURITY.md).
The engineering threat model is in
[the developer manual](../dev/security/threat-model.md).

## Principles

- **Local-first:** the server, database, model and device data run on infrastructure
  you control. Cloud model providers are optional.
- **Least privilege:** users, devices, agents, tools and plugins have separate
  identities and permissions.
- **Explicit consent:** device collectors are opt-in and can be revoked per device.
- **Auditable:** authentication, admin actions and tool calls are recorded.
- **Bounded execution:** tool calls have permissions, timeouts and (where available)
  a sandbox.
- **No security theatre:** known limitations are listed below.

## Authentication and sessions

- Passwords and recovery codes are hashed with bcrypt; plaintext passwords are
  never stored.
- User sessions are random tokens stored as hashes with an expiry. Logout,
  password reset and admin disable/delete revoke sessions.
- Device credentials are separate from user sessions, scoped, expiring and
  revocable. Raw device tokens are shown once and stored as hashes.
- Session IDs are random tokens stored as hashes with an expiry. Set
  `VIRA_SESSION_SECRET` to a long random value before exposing the server.
- `auth_cookie_secure: true` marks the session cookie `Secure` when the server
  is behind HTTPS. The tracked default is `false` so a local
  `http://localhost:8000` first run can keep its session; enable it before
  exposing VIRA through HTTPS.
- The session cookie is `HttpOnly` and `SameSite=Lax`.
- Cookie-authenticated writes reject cross-site `Origin`/`Referer` values
  (`csrf_blocked`), while bearer/device clients are unaffected.
- Responses include CSP, HSTS (on HTTPS), `X-Frame-Options`, `X-Content-Type-Options`,
  `Referrer-Policy` and `Cross-Origin-Resource-Policy`.
- Login, pairing, setup and admin routes are rate-limited. Forwarded client
  headers (`CF-Connecting-IP` or the first `X-Forwarded-For` hop) are trusted only
  when the immediate peer is listed in `VIRA_TRUSTED_PROXIES`; direct clients
  cannot spoof them. Rate-limit counters are per API process, so multi-worker
  deployments should enforce an additional limit at the reverse proxy.
- Interactive `/docs` and `/redoc` are disabled by default.
- Public exposure is an explicit choice. If you use a Cloudflare named tunnel,
  set a strong admin password, keep rate limits enabled and consider Cloudflare
  Access. For private-only access, use the LAN or Tailscale provider. See
  [Remote access](remote-access.md).

## Authorization

- Users have `admin` or `user` roles.
- Device access is granted per user/device through explicit access rows.
- Admin-only routes cover users, fleet, audit, jobs, backups, health, metrics,
  configuration, plugins, MCP servers and updates.
- Tool execution checks the tool permission, the agent’s runtime permission, and
  installed-MCP allow/deny policies.
- Database tools add a further role gate: custom SQL requires an administrator;
  every user can read only their own account summary.

## Destructive tool approvals

Destructive calls do not execute immediately. Shell, filesystem writes, sandbox
writes/execute/install and any tool configured as destructive create an
**approval request** and the agent waits for the decision.

- The request records the tool, action, redacted arguments, proposed resource
  scope, caller, agent, run and expiry (30 minutes by default; configurable with
  `approval_ttl_seconds`). When approving,
  choose **This call only**, **This run**, **This conversation**, **This
  project**, or **Always**, and choose the exact resource or its parent folder.
  Each grant covers matching calls only within its temporal scope, principal,
  agent, environment and resource pattern; an outside folder, environment,
  agent or expired grant needs a new approval.
- Grants can optionally include delegated child agents. Without that choice, a
  parent approval never authorizes a subagent, even inside the same run.
- Reusable grants are created by administrators; normal users cannot self-issue
  a grant to bypass an approval.
- Scheduled and workflow runs never block waiting for a human. If they need
  approval, they create a pending request and an in-app notification; approving
  it creates a grant that later matching calls can use.
- Resource scopes cover workspace files and commands, MCP servers/tools,
  knowledge, devices, personal context and database reads. Development work
  uses `dev.read`, `dev.write`, `dev.list`, `dev.exec` and `dev.reset`, all
  bound to one persistent workspace container. Read, write, execute and reset
  remain separate capabilities, so approving one does not silently authorize
  the others.
- `dev.exec` is the command surface for the workspace container. It returns
  the exit code and output, and environment state persists between calls until
  `dev.reset`.
- The legacy `workspace.*`, `sandbox.*`, `shell.*`, `runtime.run` and
  `project.run` tools have been removed. Approval, resource scope and audit
  apply to the single `dev.*` surface.
- The **Permissions** page lists active, expired and revoked grants with their
  resource pattern, environment, temporal scope, agent, delegation flag, use
  count and expiry. The grant owner or an administrator can revoke one
  immediately.
- The chat window shows a blocking approval dialog with the redacted tool
  input and **Approve**/**Reject** buttons; the run inspector keeps the same
  card as a persistent record. Pending approvals are reloaded from
  `/api/v1/approvals` when a run is opened again, with a short polling fallback
  while a run is active so a missed stream event cannot leave it blocked.
- Approving one call never authorizes a different tool, action, argument set or
  run. Denying or timing out returns a normal tool error to the model, which
  can explain it or choose another path.
- The tool call waits `security.approvals.wait_seconds` (150 seconds by
  default) before returning a timeout error. The approval itself remains
  pending until its TTL, but a timeout does not execute anything.
- Every decision is written to the audit log.
- Approvals are enabled by `security.approvals.enabled` in `config.yaml`; the
  tool/operation lists can be extended without changing code.

Agents reference a named policy from `security.policy`:

```yaml
policy: coder
```

The policy grants capabilities and its ordered rules decide allow, ask or deny.
Role grants are the maximum; an agent policy can only narrow them. Approval
cannot override a deny.

This is a human gate, not a sandbox. It limits accidental or injected destructive
actions and leaves an audit trail.

## Device sensing and consent

- VIRA Client collectors are individually enabled and can be disabled at any time.
- Consent is stored per device and collector with purpose and retention.
- The ingestion path rejects events for collectors that are not consented
  (`consent_denied`) and applies retention overrides.
- The server itself is registered as a device, but local sensors are separate from
  remote device data.
- Inside Docker, host sensor visibility is limited by the container boundary. This
  is a deliberate safety trade-off, not a promise of full host telemetry.

## Encryption

- Backup artifacts are encrypted by default. Set `backup_encryption_key` to use
  your own key; otherwise VIRA creates `backup.key` in the data directory with
  owner-only permissions.
- Preserve `backup.key` separately from the backup files. Without it, encrypted
  backups cannot be restored.
- Protect the host, the database file and the data volumes with OS permissions
  and disk encryption. This is not full-database encryption.

## Container and sandbox

- The server image runs as a non-root user.
- The default Compose services use `no-new-privileges: true`, drop **all** Linux
  capabilities, run with a **read-only root filesystem** and a small `noexec`
  `/tmp` tmpfs, and set process limits.
- The default Compose file does **not** use `privileged`, but it **does mount
  `/var/run/docker.sock`** so the container sandbox can create sibling workspace
  containers. Docker socket access is effectively host control: only enable it
  on a trusted host. If you do not need `dev.*`/sandbox execution, remove the
  socket mount and those tools will return a typed 503 instead.
- The default container sandbox gives each workspace its own container with CPU,
  memory, process and timeout limits. Bubblewrap remains available for host
  installs where namespace creation is permitted. Both are development
  boundaries, **not** a defence against hostile code. Use a separate VM for
  stronger isolation.
- Sandbox workspaces are persistent and owned by an agent plus the signed-in
  user; explicit sandbox IDs owned by another user are rejected. Commands run
  with a cleared environment, read-only system paths, `--cap-drop ALL`, and only
  the workspace and artifacts mounts writable.
- The shipped policy allows workspace read/write and shell execution by
  default, so a chat agent can inspect, edit and build inside its assigned
  workspace without a prompt for every action. Sandbox lifecycle/write and
  knowledge writes still ask for approval. Change the policy rules to tighten
  or relax this.
- Plugins run in-process and are treated as trusted local code. Install only
  plugins you trust.

### What host sensing looks like inside Docker

Docker is a boundary, not magic. Inside the server container:

- hardware/CPU/memory/process sensors see the **container's** view of the host,
  subject to cgroup limits and the container's PID namespace;
- filesystem sensors see only paths mounted into the container (by default the
  data volume and `/app`);
- network sensors see the container network namespace;
- phone/desktop signals (app usage, focus, battery, health) come from **VIRA
  Link**, not from the server container.

If you need richer host telemetry, run trusted sensors outside the container and
ingest through the normal consent-gated event path. Do not mount the Docker
socket or run the container privileged to work around this.

## Database tools

The read-only database MCP server (`database_query`) is deliberately constrained:

- one `SELECT` or `WITH` statement;
- read-only SQLite connection (`mode=ro`, `query_only`) or read-only PostgreSQL
  session;
- write keywords, multiple statements, `PRAGMA`, `ATTACH`, secret columns and
  internal tables rejected;
- maximum 200 rows, statement timeout and result-size caps;
- custom SQL restricted to administrators;
- caller identity injected by the agent loop, never trusted from the model;
- `{{caller_user_id}}` for the signed-in user.

See [Server design](../dev/designs/server/04-components.md).

## Audit and observability

- `auth_audit` records authentication, admin and device actions with allowed/denied
  status and correlation IDs.
- `tool_calls` records the qualified tool name, redacted request and result,
  status, permission decision, duration, agent, user, run and correlation id.
  Redaction removes secret-looking keys and token-shaped values before storage.
  Treat the table as sensitive: redaction is defensive, not a substitute for
  scoping.
- The dashboard exposes audit, metrics, health, jobs and alerts to administrators.
- Administrators can export a **redacted** audit trail:

  ```bash
  curl -s "http://localhost:8000/api/v1/admin/audit/export?kind=all&format=json" \
    -H "Authorization: Bearer <admin-session>" > vira-audit.json
  ```

  Secret-looking keys and token-shaped values are replaced with `[REDACTED]`,
  session hashes are not exported, and the export itself is audited. CSV is
  available with `format=csv`; `kind` is `audit`, `tool_calls` or `all`.

## Backups, RPO and RTO

- The worker schedules a database backup every **24 hours**; this gives a
  documented **RPO target of 24 hours**. `jobs.backup_keep` controls retention.
- **RTO** depends on database size and host speed. Measure it on your own data
  rather than assuming a number.
- Run the non-destructive drill to record both on your machine:

  ```bash
  python3 scripts/backup_drill.py --write docs/dev/runbooks/backup-restore.md
  ```

  The drill creates a real backup, copies it, opens it independently and runs
  `PRAGMA integrity_check`. It never overwrites the live database.
- Restore procedure: stop the API and worker, run `scripts/restore.sh <backup>`,
  start the services and verify `/livez`, sign-in and recent conversations. A
  `pre-restore` safety copy is kept.
- Back up the database, workspaces and storage volumes together, and keep the
  backup encryption key (`backup_encryption_key` or `data/backup.key`)
  separately from the backup artifacts.

Current drill evidence: [backup and restore drill](../dev/runbooks/backup-restore.md).

## Supply chain and CI

- The repository CI runs **gitleaks** secret scanning and **pip-audit** against
  `requirements.txt` on every push and pull request, plus a weekly scheduled run.
- Release artifacts include checksums where the release workflow produces them.
- Plugins/MCP servers are third-party code. Review the manifest and permissions
  before installing.

## Generated tools and agents

Generated artifacts follow **draft → approved → enabled** and can only be
approved/enabled by an administrator. A draft or disabled artifact is never
registered and is re-checked at invocation time, so it cannot execute just
because a model asked for it. Generated tools are restricted to one HTTPS GET
with an explicit host allow-list, no custom headers or secrets, SSRF checks and
bounded, optionally JSON-validated output. Generated agents run with an
allow-listed tool set and a step budget. Every transition is audited in
**Agents → Generated tools and agents**.

## Client diagnostics

VIRA Client diagnostics are **off by default**. When enabled, errors are stored
locally with a bounded history and are uploaded only when the user chooses **Send
diagnostic report**. The client removes credentials, URLs, token-shaped text,
device identifiers, usernames and chat/event content before storage; the server
applies a second redaction pass and stores the report in the administrator audit
view. See the [platform matrix](platforms.md#diagnostics).

## Network exposure

- By default, Compose publishes port 8000 on `0.0.0.0`. To restrict it to the local
  machine, set `VIRA_BIND_ADDRESS=127.0.0.1` in `.env`.
- Put VIRA behind a TLS-terminating reverse proxy before exposing it beyond a
  trusted network.
- Do not publish Ollama (`11434`) to the internet.
- Rate limits are configured in `config.yaml` under `rate_limits`.

## Known limitations

- Prompt injection is an open problem. Tool output and retrieved documents are
  treated as untrusted, but no system can guarantee safe behaviour for every model.
- The Bubblewrap sandbox is not a virtual-machine boundary.
- Plugins are trusted in-process code.
- CORS is intentionally narrow for local HTTP; a production reverse proxy still
  needs its own policy.
- SQLite file access is protected by OS permissions, not by application-level
  encryption of the whole file.
- Backups are only as good as the tested restore process. Run the drill.
- Multi-user isolation has tests, but it is not a formally audited multi-tenant
  boundary.
- Approval gates require a human decision and are not a sandbox or a policy
  engine. A destructive tool outside the configured list is not automatically
  gated.

## How to verify

```bash
# approvals, isolation, redaction and audit export
python3 -m unittest vira.tests.security.test_security_phase3 -v

# multi-user / multi-device isolation and stream ACL
python3 -m unittest vira.tests.devices.test_multi_device -v

# read-only database tool boundary
python3 -m unittest vira.tests.tools.test_database_query -v

# backup/restore drill
python3 scripts/backup_drill.py --json

# whole suite (recommended before a release)
python3 -m pytest vira_server/tests -q
```

Security-sensitive deployments should also run their own dependency scanning,
secret scanning, backup restore drills and penetration testing. The engineering
detail for each threat is in the
[threat model](../dev/security/threat-model.md).
