# VIRA Server — Whitebox Fix Plan

- **Source report:** `VIRA_SERVER_WHITEBOX_REPORT.md`
- **Base commit:** `2743d17`
- **Purpose:** order the 26 findings by implementation coupling so earlier fixes do not destabilize
  later ones.
- **Rule:** one finding per branch/PR. Do not bundle opportunistic cleanup.
- **Completed:** WB-11 (`f104944`), WB-09 (implemented, pending commit),
  WB-08 (implemented, pending commit), WB-05 (implemented, pending commit),
  WB-22 (implemented, pending commit), WB-23 (implemented, pending commit),
  WB-20 (implemented, pending commit), WB-15 (implemented, pending commit),
  WB-07 (implemented, pending commit), WB-02 (implemented, pending commit),
  WB-17 (implemented, pending commit), WB-25 (implemented, pending commit),
  WB-21 (implemented, pending commit), WB-14 (implemented, pending commit),
  WB-06 (implemented, pending commit), WB-04 (implemented, pending commit),
  WB-03 (implemented, pending commit), WB-12 (implemented, pending commit),
  WB-01 (implemented, pending commit).
- **Next:** none — all 26 planned fixes implemented; awaiting review/commit.

The list is sorted by **coupling and blast radius first**, not by severity. A critical issue that
requires changing the identity/data lifecycle is scheduled late because it has the widest blast
radius. A hotfix note is included for the two critical identity findings so they are not postponed
until the entire queue is complete.

---

## 0. Typing rules for every fix

These apply to every item in this plan, including bug fixes and small edits:

- Annotate every new or changed function and method, including all parameters and the return type.
- Use concrete types at boundaries: Pydantic models, dataclasses, enums, `TypedDict` and concrete
  generics (`dict[str, str]`, `list[ToolCall]`, `tuple[str, ...]`).
- No bare `dict`, `list` or `tuple` in a public contract.
- Avoid `Any` and `object` except at a raw JSON/provider boundary, and convert immediately into a
  typed model.
- Annotate local variables when the type is not obvious, especially values from SQL, HTTP, JSON,
  config and plugin boundaries.
- Use `X | None` for nullable values.
- No unexplained `# type: ignore`.
- Do not use `getattr`/`setattr` to bypass a missing typed field; add the field to the owning model.
- Do not add a new wrapper, adapter, duplicate model or service unless the owning module's contract
  requires it.

Definition of done for each fix: focused regression test, `python3 -m pytest vira_server/tests -q`,
updated docs if behavior changed, and no new untyped code.

---

## 1. Ordered fix list

| Order | Finding | Fix | Coupling | Why this order is safe |
|---:|---|---|---|---|
| 1 | WB-11 | Make `/docs` and `/redoc` configurable and disabled by default | Very low | Only `create_app()` construction and docs/tests; no runtime data contracts. |
| 2 | WB-09 | Add admin checks to `/api/v1/admin/jobs` and `/api/v1/ops/alerts` | Very low | Two local route guards; canonical routes already have the correct dependency. |
| 3 | WB-08 | Require admin for `/app/v1/models/select` | Very low | One client-API handler; canonical route already enforces it. |
| 4 | WB-05 | Redact MCP `env` values for non-admin callers | Low | One response DTO/mapping plus one route; no database schema change. |
| 5 | WB-22 | Make admin `/api/v1/tools/calls` list all users' calls | Low | One route branch; store already supports `user_id=None`. |
| 6 | WB-23 | Return persisted timestamps from create endpoints | Low | Mechanical store/model return changes; no authorization surface. |
| 7 | WB-20 | Add configurable approval TTL, default 30 minutes | Low | Settings + approval create path; no cross-module data migration. |
| 8 | WB-15 | Wire `VIRA_LOG_JSON`, `VIRA_ACCESS_LOG`, `VIRA_UVICORN_LOG_LEVEL` | Low | Settings and process entry points only. |
| 9 | WB-07 | Enforce household admin role and organization membership listing | Low/medium | Identity service methods and their routes; no new storage model. |
| 10 | WB-02 | Add last-admin protection to delete/demote/disable/self-delete | Medium | Identity service only, but security-critical; see hotfix note. |
| 11 | WB-18 | Audit failed logins, lockouts, logout and membership changes | Medium | Identity audit path; additive rows, no schema break. |
| 12 | WB-19 | Regenerate/fix configuration reference and add example validation | Medium | Docs plus optional config migration; no runtime route changes. |
| 13 | WB-16 | Align security docs with code; add or remove claimed headers/CSRF controls | Medium | Either docs-only or one middleware component; decide contract first. |
| 14 | WB-13 | Stop exempting the entire `/app` prefix from rate limiting | Medium | One middleware path predicate; isolated behavior change. |
| 15 | WB-10 | Split public minimal health from admin health/metrics | Medium | App route registration + DTO projection; no storage change. |
| 16 | WB-24 | Align console health contract (`state`, components, schema version) | Medium | Server DTO/frontend consumer; no authorization surface. |
| 17 | WB-26 | Schedule session/login-attempt cleanup and register handlers in the executing process | Medium | Scheduler/identity/worker wiring; existing handlers already exist. |
| 18 | WB-17 | Make redaction key-aware and JSON/quoted-value aware | Medium/high | Core utility used by logs/tool audit; requires focused regression matrix. |
| 19 | WB-25 | Bridge `/api/v1/events/stream` to the event bus or remove the live claim | Medium/high | Compatibility route + event bus subscription/filtering. |
| 20 | WB-21 | Replace hard-coded SQLite backup with a database backend adapter | Medium/high | Operations + database contract; needs SQLite/Postgres test matrix. |
| 21 | WB-14 | Implement explicit trusted-proxy handling and document multi-worker limits | High | Middleware/settings plus deployment docs; affects all rate-limit keys. |
| 22 | WB-06 | Scope agent definition/version/prompt-history reads to the owner | High | Agent service plus three read routes; must preserve admin and built-in behavior. |
| 23 | WB-04 | Require verified organization membership for knowledge read/write/promote | High | Knowledge policy/service plus canonical, compatibility and client routes. |
| 24 | WB-03 | Make grants approval-derived or admin-created; add provenance | High | Security store/service/route contract; may require a schema migration. |
| 25 | WB-12 | Add one error-handler layer for validation, HTTP and unexpected exceptions | High | App-wide middleware/exception behavior; can change every error response. |
| 26 | WB-01 | Centralize user deletion, cascade all owned rows and stop user-ID reuse | Highest | Cross-module identity lifecycle, schema/foreign keys and every domain store. |

---

## 2. Hotfix note for the two critical identity findings

WB-02 and WB-01 are ordered late because their blast radius is high. They should not wait for every
low-coupling item above, but they should be handled in this safe sequence:

1. **WB-02 first** — add last-admin guards in `IdentityService.update_user`, `delete_user` and
   `AccountService.delete`. This is a small identity-only change and blocks the "delete last admin,
   reopen setup" takeover.
2. **WB-01a** — stop ID reuse with a migration (`users.id INTEGER PRIMARY KEY AUTOINCREMENT` or a new
   immutable public identifier). This narrows the inheritance exploit even before full cleanup.
3. **WB-01b** — add one centralized user-deletion transaction that calls every module's
   `delete_user_data`, including security/tools/agents/organization ownership, and add foreign
   keys/cascades where practical.

Do not implement WB-01b as a set of unrelated `DELETE` statements scattered across routes; that is
how the current inconsistency happened.

---

## 3. Dependency and sequencing notes

- **WB-02 before WB-01b.** The deletion path must not be able to remove the last administrator while
  it is being rewritten.
- **WB-17 before WB-05/WB-18 if reusing the redactor.** MCP and audit redaction should use one
  key-aware utility rather than local `if key == "env"` checks.
- **WB-12 before or with WB-13/WB-14.** Rate-limit and origin rejections currently use a different
  error shape; unify the envelope first or in the same branch.
- **WB-04 before WB-03? No.** Grant bypass is in the security module and can be fixed independently.
  Do not couple knowledge authorization to security grant changes.
- **WB-06 before WB-04? No.** They are independent. WB-06 is smaller because it only changes agent
  read visibility.
- **WB-21 can be deferred behind a typed `DatabaseBackup` contract.** Do not add a PostgreSQL backup
  path inside `BackupService`; that would duplicate database logic.
- **WB-24 should follow WB-10.** Decide the public/admin health DTO first, then align the console.
- **WB-26 should follow WB-02/WB-01 if it touches user lifecycle.** Otherwise it can be scheduled
  independently.

---

## 4. Per-fix acceptance tests

| Finding | Required regression test |
|---|---|
| WB-11 | `/docs` and `/redoc` return 404/disabled by default; enabled only by explicit setting. |
| WB-09 | Non-admin gets 403 on compat admin jobs/alerts; admin gets 200. |
| WB-08 | Non-admin gets 403 on client and canonical model selection; admin can select. |
| WB-05 | Admin creates MCP env; non-admin list contains no env values but reports `has_env=true`. |
| WB-22 | Normal user invokes a tool; admin sees the call, user sees only their own. |
| WB-23 | Create response and later GET have identical persisted timestamps. |
| WB-20 | Approval created without override expires in 1800s; configured TTL is honored. |
| WB-15 | `VIRA_LOG_JSON=1` produces JSON; `VIRA_ACCESS_LOG=0` suppresses access lines. |
| WB-07 | Guest cannot add admin; non-member cannot list organization members. |
| WB-02 | Last admin cannot delete/demote/disable self; setup does not reopen after attempted deletion. |
| WB-18 | Failed-login/lockout/logout/member-change events appear in audit without secrets. |
| WB-19 | Every YAML example in the configuration reference loads with `load_settings()`. |
| WB-16 | Security header/CSRF behavior matches the documented contract, or docs are corrected. |
| WB-13 | `/app/v1/auth/login` is limited; `/app/index.html` is exempt. |
| WB-10 | Anonymous health is minimal; metrics and detailed health require admin. |
| WB-24 | Console renders server state/schema/components from the typed contract. |
| WB-26 | Expired session/login-attempt rows are removed by the scheduled cleanup job. |
| WB-17 | JSON, nested dict and quoted-key secrets are redacted in logs and tool audit. |
| WB-25 | A published user-visible event arrives on the authenticated SSE stream. |
| WB-21 | Backup/restore works for default SQLite, custom SQLite URL and configured PostgreSQL. |
| WB-14 | Spoofed proxy headers are ignored from untrusted peers and honored from trusted peers. |
| WB-06 | User B cannot read user A's agent detail, versions or prompt history; admin can. |
| WB-04 | Non-member cannot search/write/promote into an org through any of the three API surfaces. |
| WB-03 | A user cannot create a grant that converts an `ask` decision into `allow` without approval. |
| WB-12 | 401/403/404/405/409/422/429/500 use one envelope, correlation ID and security headers. |
| WB-01 | Admin delete and self-delete purge all owned rows; a new user with a reused ID sees none. |

---

## 5. Suggested branch names

```text
fix/wb-11-disable-api-docs-by-default
fix/wb-09-compat-admin-route-parity
fix/wb-08-client-model-select-admin
fix/wb-05-redact-mcp-env
fix/wb-22-admin-tool-audit-scope
fix/wb-23-persisted-create-timestamps
fix/wb-20-configurable-approval-ttl
fix/wb-15-wire-logging-flags
fix/wb-07-household-org-role-checks
fix/wb-02-last-admin-protection
fix/wb-18-auth-audit-coverage
fix/wb-19-config-reference-validation
fix/wb-16-security-docs-contract
fix/wb-13-rate-limit-app-prefix
fix/wb-10-health-metrics-auth
fix/wb-24-console-health-contract
fix/wb-26-schedule-auth-cleanup
fix/wb-17-key-aware-redaction
fix/wb-25-event-stream-bridge
fix/wb-21-database-backup-adapter
fix/wb-14-trusted-proxy-rate-limit
fix/wb-06-agent-read-ownership
fix/wb-04-knowledge-org-membership
fix/wb-03-grant-provenance
fix/wb-12-unified-error-envelope
fix/wb-01-user-deletion-lifecycle
```

---

## 6. Do not do

- Do not fix WB-01 by adding a second user table or a new identity service.
- Do not fix WB-04 by dropping `organization_id` from requests; users still need to select their
  organizations.
- Do not fix WB-03 by removing grants entirely; approvals are supposed to create bounded grants.
- Do not fix WB-12 by wrapping every route in `try/except`; use exception handlers at the application
  boundary.
- Do not fix WB-13 by exempting `/app/v1` from auth or by moving the client API under `/api`.
- Do not add bare `dict`/`Any` in any of these fixes. If a JSON boundary needs a raw type, define a
  Pydantic model immediately.
