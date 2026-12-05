# Configuration reference

VIRA reads `config.yaml` from the repository root (override with `VIRA_CONFIG`).
The dashboard can edit it and reload the runtime.

The canonical file is
[`config.yaml`](https://github.com/Vishalsng112/VIRA/blob/main/config.yaml).
The table below is a map of the top-level sections, not a replacement for the
file's inline comments.

| Section | Controls |
|---|---|
| `kernel` | Name, checkpoint, log and plugin directories |
| `plugins` | Plugin search paths, write-tool permission and plugin data directory |
| `auth` | Session secret, cookie name, session lifetime, HTTPS-only and database URL |
| `devices` | Device credential lifetime, local device backend and event policy |
| `sandbox` | Backend (`bubblewrap`/`container`), runtime, image, host workspace root, network, timeouts, CPU/memory limits |
| `tools` | Tool workspace root |
| `security` | Default tool permissions |
| `rate_limits` | Enablement and per-route limits |
| `jobs` | Worker interval, rollup and retention windows, backup count |
| `agent_mailbox` | Durable agent-message retention and cross-process poll interval |
| `agent_scheduler` | Proactive schedule tick, concurrency, locks, timeout and quiet-hours defaults |
| `notifications` | In-app notification delivery and optional webhook provider |
| `metrics` | Enablement and retention |
| `knowledge` | Embedding provider/model, endpoint, timeout and batch size |
| `sensors` | Per-sensor enablement and polling settings |
| `server.llm_providers` | Provider endpoints, models, context window and Ollama request options |
| `agents` | Enabled agents and their settings |
| `mcp_server` | MCP server command and permissions |
| `database_mcp` | Built-in read-only database MCP server |
| `agent_policy` | Persisted-agent loading, allowed modules, default chat profile, custom profiles directory and profile output-token budget |

## Environment overrides

Docker deployments use `.env` for the values that most often change:

| Variable | Purpose | Default |
|---|---|---|
| `VIRA_BIND_ADDRESS` | Interface the server binds to | `127.0.0.1` |
| `VIRA_PORT` | Host port | `8000` |
| `VIRA_OLLAMA_MODEL` | Model the bundled Ollama pulls | `qwen3.5:9b` |
| `VIRA_CONFIG` | Path to an alternate `config.yaml` | `config.yaml` |
| `VIRA_TRUSTED_PROXIES` | Comma-separated proxy IPs/CIDRs trusted for forwarded headers | `127.0.0.1` |
| `VIRA_API_RATE_LIMIT_PER_MINUTE` | Generic per-client API request limit | `600` |
| `VIRA_API_DOCS_ENABLED` | Enable `/docs` and `/redoc` | off |
| `VIRA_APPROVAL_TTL_SECONDS` | Approval request lifetime | `1800` |
| `VIRA_LOG_LEVEL` | Console log threshold (`TRACE`, `DEBUG`, `INFO`, `WARNING`, `ERROR`) | `INFO` |
| `VIRA_LOG_JSON` | Emit structured JSON logs instead of the console format | off |
| `VIRA_ACCESS_LOG` | Log each HTTP request (noisy with dashboard polling) | off |
| `VIRA_UVICORN_LOG_LEVEL` | Uvicorn's own startup/error log level | `info` |

See [`.env.example`](https://github.com/Vishalsng112/VIRA/blob/main/.env.example)
for the full set.

`VIRA_TRUSTED_PROXIES` accepts comma-separated IPs or CIDRs. Forwarded client
headers are ignored unless the immediate peer is in that list. Generic rate-limit
counters are held per API process; with multiple Uvicorn workers or replicas,
apply the effective limit at the reverse proxy or account for the worker count.

## Validation and doctor

Run the first-run doctor after editing configuration:

```bash
python -m vira_server doctor
```

It checks the runtime dependencies before the server reaches the browser:

| Check | Fails when |
|---|---|
| Python dependencies | A required package is missing |
| `data_dir`, `workspace_root`, `storage_root` | A configured path is not writable |
| `database`, `sqlite` | The database is unhealthy or unavailable |
| `llm` | The configured provider is unreachable, the selected Ollama model is missing, or `context_window` exceeds the model context |
| `sandbox` | The configured sandbox backend or runtime is unavailable |

The command exits non-zero and names every failed check.

## Ollama provider options

`server.llm_providers.<name>.options` is passed directly to Ollama's request
`options` object, so any parameter the installed Ollama version supports can be
set there. Provider values are final: agents cannot override them.

```yaml
server:
  default_llm_provider: local
  llm_providers:
    local:
      type: ollama
      base_url: http://127.0.0.1:11434
      models:
        - qwen3.5:9b
      context_window: 32768   # console metadata and num_ctx fallback
      options:
        num_ctx: 32768
        temperature: 0.2
        top_p: 0.9
        repeat_penalty: 1.05
      keep_alive: 30m         # top-level Ollama field
      think: false            # top-level Ollama field
```

`keep_alive` and `think` are top-level Ollama request fields and do not belong
inside `options`. The default configuration disables thinking; omit `think` to
use the model's default. If `options.num_ctx` is absent, `context_window` is
used as the fallback. The console also discovers installed Ollama models from
`/api/tags`, so the `models` list is only the startup default and fallback.

`temperature` is omitted unless `options.temperature` is set, so Ollama uses
the model's own sampling default. Add it to `options` to pin a value.

## Knowledge embeddings

Knowledge vectors can use Ollama embedding models:

```yaml
server:
  knowledge:
    embedding_provider: ollama
    embedding_model: qwen3-embedding:0.6b
    embedding_base_url: ""          # blank = local Ollama
    embedding_timeout_seconds: 30
    embedding_batch_size: 32
    context_chars: 4000
    chunk_tokens: 256
    chunk_overlap_tokens: 32
    max_upload_bytes: 20000000
    episode_ttl_days: 30
    memory_dedup_threshold: 0.94
    memory_summary_model: ""       # blank = active chat model
    memory_compaction_interval_hours: 24
    memory_compaction_keep: 50
    reranker_provider: ollama
    reranker_model: qwen3.5:9b
    reranker_base_url: ""          # blank = local Ollama
    reranker_timeout_seconds: 20
    reranker_top_n: 20
```

`embedding_provider: hash` remains available for dependency-free tests and
offline runs. A blank embedding or reranker base URL inherits the configured
Ollama provider URL, so `VIRA_OLLAMA_URL` moves chat, embeddings and reranking
together. Use `VIRA_EMBEDDING_BASE_URL` or `VIRA_RERANKER_BASE_URL` to point
those features at a different host. `context_chars` caps the knowledge excerpt
injected into an agent's system context. `sqlite-vec` provides the ANN candidate index on SQLite; PostgreSQL uses
pgvector when the extension is available. Otherwise the exact vector path is
used. The Ollama reranker is enabled in the default config; set
`reranker_provider: ""` to disable it when latency matters more than precision.
Memory summaries use the active chat model unless `memory_summary_model` is set,
and the worker compacts memories every `memory_compaction_interval_hours`. `chunk_tokens` and `chunk_overlap_tokens` control
structure-aware chunking. Uploads above `max_upload_bytes` are rejected.

Large uploads can use the multipart endpoint instead of base64 JSON:

```text
POST /api/v1/rag/documents/upload
```

Small documents embed inline; when a worker is running, embedding jobs are
durable and retried through the operations queue. Changing the provider or model requires a full reindex:

```bash
curl -X POST -b cookie.txt \
  http://127.0.0.1:8000/api/v1/knowledge/admin/reindex-embeddings
```

The vector index records provider, model and dimensions per row. Vectors from a
previous model are ignored until reindexed, so changing models does not silently
mix incompatible embeddings.

## Retrieval evaluation

Run the committed golden-query dataset without touching live data:

```bash
python -m vira_server knowledge-eval --config config.yaml --min-recall 0.8
```

The command seeds a temporary database with the dataset corpus, runs the
configured embedding model and reranker, prints recall@k, MRR, false-positive
rate and p50/p95 latency, and exits non-zero when a threshold fails. Add
`--json` for machine-readable output.

Check that the model selects the correct development tool:

```bash
python -m vira_server tool-eval --config config.yaml --min-accuracy 0.8
```

It exercises `dev.exec`, `dev.read`, `dev.write`, `dev.list`, `dev.snapshot`,
`dev.restore` and `dev.reset` against the configured model.

Alert thresholds for retrieval live in the server settings:

```text
alert_knowledge_latency_ms
alert_knowledge_min_recall
alert_knowledge_max_fpr
alert_knowledge_stale_vectors
alert_knowledge_orphan_vectors
```

## Agent mailbox

```yaml
agent_mailbox:
  retention_days: 7          # delivered/acked message retention
  poll_interval_seconds: 1   # cross-process pending-delivery poll
```

## Proactive agents and notifications

```yaml
agent_scheduler:
  enabled: true
  tick_seconds: 20          # how often due schedules are claimed
  max_concurrent: 2         # simultaneous scheduled agent runs
  max_runs_per_tick: 10
  lock_seconds: 300         # crash-safe claim expiry
  run_timeout_seconds: 240
  notify_on_error: true

notifications:
  webhook_url: ""           # optional external delivery
  webhook_timeout_seconds: 10
  max_attempts: 3
  push_provider: "none"     # none | relay | fcm
  push_relay_url: ""        # gateway mode
  push_relay_token: ""
  push_timeout_seconds: 10
  fcm_service_account_file: ""   # FCM mode
  fcm_project_id: ""
```

Schedules are created per user through `/api/v1/agent-schedules`. Each schedule
can carry a structured `input` object (for example
`{"mode": "evening"}`) that is merged into the agent's `TaskRequest.input`.
See [Proactive agents](../user/proactive-agents.md) for the workflow.

## Security-critical keys

!!! danger "Before exposing VIRA beyond localhost"
    - Set `auth.secret_key` to a long random value.
    - Set `auth_cookie_secure: true` and terminate TLS at a reverse proxy.
    - Set a long random `VIRA_SESSION_SECRET`.
    - Review `tools` and `security.policy`.
    - Keep port `8000` behind the reverse proxy.

The Bubblewrap sandbox is for development workloads, not hostile code. Use a
container or VM for a stronger boundary. See
[Sandbox execution environments](../dev/designs/sandbox-execution.md) for the
full lifecycle, operations and policy reference.

### Sandbox keys

| Key | Default | Purpose |
|---|---|---|
| `backend` | `bubblewrap` | Execution backend (Bubblewrap is the supported backend) |
| `root` | `/AgentWorkspace` | Writable root for sandbox workspaces and archives |
| `bwrap_binary` | `bwrap` | Override the Bubblewrap executable path |
| `network_enabled` | `false` | Default outbound network access |
| `timeout_seconds` | `900` | Maximum wall clock per command |
| `max_processes` | `128` | Process/thread headroom |
| `cpu_seconds` | `600` | RLIMIT_CPU |
| `memory_mb` | `2048` | RLIMIT_AS |
| `allow_package_install` | `true` | Enable `pip`/`npm` installs |
| `allow_shell` | `true` | Allow shell command strings (`bash -lc`) |
| `workspace_quota_mb` | `2048` | Soft quota for project files |
| `max_output_bytes` | `200000` | Per-stream output cap |

Individual sandboxes may override these values at creation with the
`policy` argument of the `sandbox` tool. `security.approvals` still gates
destructive operations.

## Tool approvals

Policy decides whether a call needs approval. Approval delivery settings only
control the request queue.

### Policy rules

`security.policy` is the single decision point for tool calls:

```yaml
security:
  policy:
    default: deny
    default_policy: chat
    roles:
      admin:
        grants: ["*"]
      user:
        grants: [filesystem.read, filesystem.write, process.inspect,
                 process.execute, network.fetch, database.read,
                 personal.read, memory.write, external.tool]
    policies:
      chat:
        grants: [filesystem.read, filesystem.write, process.inspect,
                 process.execute, network.fetch, database.read,
                 personal.read, memory.write, external.tool]
        scope: ["workspace:/**", "sandbox:/**", "url:**", "db:*",
                "command:*", "tool:*", "knowledge:*", "personal:*",
                "device:*", "mcp:*"]
        rules:
          - id: host-workspace-write
            match: {capability: filesystem.write, environment: host_workspace}
            effect: ask
          - id: sensitive-host-command
            match: {capability: process.inspect, command_class: sensitive_read}
            effect: ask
          - id: blocked-host-command
            match: {capability: process.inspect, command_class: blocked}
            effect: deny
          - id: allow-safe-host-command
            match: {capability: process.inspect, command_class: safe_read}
            effect: allow
          - id: allow-sandbox
            match: {environment: sandbox}
            effect: allow
```

Role grants are the maximum. A policy can only narrow them; both checks must
pass. Agents select a policy:

```yaml
agents:
  - name: Chatbot
    config:
      policy: chat
```

Rules are ordered; the last matching rule wins. Match fields are `tool`,
`capability`, `action`, `environment`, `resource`, `command_class`, `risk`,
`agent` and `role`. Unknown fields are config errors.

### Reusable grants

An approval can create a bounded reusable grant instead of authorizing only
one call:

```yaml
security:
  grants:
    conversation_days: 7
    project_days: 30
    persistent_days: 90
    persistent_enabled: true
    persistent_requires_admin: false
```

| Key | Default | Purpose |
|---|---|---|
| `conversation_days` | `7` | Lifetime of a conversation-scoped grant |
| `project_days` | `30` | Lifetime of a project/workspace-scoped grant |
| `persistent_days` | `90` | Lifetime of an always-on grant |
| `persistent_enabled` | `true` | Allow persistent grants |
| `persistent_requires_admin` | `false` | Restrict persistent grants to admins |

A grant never overrides a policy `deny`; it only satisfies an `ask` inside its
principal, agent, environment, resource and temporal scope. Owners and
administrators can revoke grants from the Permissions console or
`DELETE /api/v1/permissions/{grant_id}`.

Approval delivery:

| Key | Default | Meaning |
|---|---|---|
| `security.approvals.enabled` | `true` | Honour `ask` decisions; disable to auto-allow them |
| `approval_ttl_seconds` | `1800` | How long a pending request stays valid |
| `wait_seconds` | `150` | How long a tool call waits for a decision |
| `poll_seconds` | `0.25` | How often the call checks the approval queue |

See [Permission architecture](../dev/designs/permission-architecture.md) for the
full model.

Explain any decision:

```bash
python -m vira_server policy-explain --agent chatbot --tool dev.write \
  --action write --path src/app.py
```

Admins can inspect an agent's effective policy at
`GET /api/v1/agents/{agent_id}/policy`. Migrate an older config once with:

```bash
python -m vira_server config-migrate --write
```

## Related

- [Docker and deployment](../user/install/docker.md)
- [Server deployment design](../dev/designs/server/08-deployment-and-adoption.md)
- [API design](../dev/designs/server/06-api-design.md)
