# Knowledge base and dynamic AGI memory

See [Memory, knowledge and context model](../architecture/memory-model.md) for
the layer boundaries between working context, episodic memory, documents and
scoped knowledge.

VIRA keeps everything an agent learns in **one scoped knowledge store**. There is
no RAG instance per user or per agent. The end goal is a single knowledge base
that the future AGI consolidation algorithm can update dynamically; this layer
provides the interfaces and connections it will use.

## Why not one store per user or agent

* Runtime agent ids are random UUIDs (`BaseAgent.agent_id`), so per-agent stores
  would lose knowledge on restart.
* Cross-agent learning, deduplication and contradiction detection become N-way
  merges instead of status transitions.
* Embedding models and dimensions must stay consistent; N stores mean N
  re-embedding migrations.
* VIRA already scopes rows (`rag_documents.organization_id`, `memories.agent_id`,
  `memories.conversation_id`). Scoping rows is the established pattern.

A per-scope physical index (Postgres partition, materialized view) is a later
scale optimisation behind the same interface.

## Scopes

| Scope | `scope_id` | Written by | Read by |
|---|---|---|---|
| `conversation` | conversation id | any agent in the run | same conversation (TTL, default 7 days) |
| `personal` | user id | agent on behalf of a user | the same user, all their agents |
| `agent` | stable role name (`researcher`, `critic`, …) | that role | same role and user |
| `org` | organization id | organization members | organization members |
| `system` | server/system id | authorized server agents/admins | authorized server agents/admins |
| `global` | — | promotion pipeline only | everyone |

Rules live in `vira/knowledge/policy.py`:

* `default_read_scopes()` returns the `(scope, scope_id)` pairs a caller may
  read. `global` is always included.
* `resolve_write_scope()` chooses `personal` when the user asked the agent to
  remember something, `agent` for autonomous learnings, and `conversation` when
  no stable role exists. `system` is explicit and requires a server/system id.
* `system` is VIRA's operational self-model (deployment facts, capabilities,
  incidents and admin policy). Normal user searches do not include it; callers
  must opt in with `scopes=["system"]` and `system_id="<server-id>"`.
* Permission strings follow `knowledge.read.{scope}`,
  `knowledge.write.{scope}`, `knowledge.promote.{scope}`.

## Lifecycle

```
agent write ──► draft / verified ──► candidate ──► promoted (global)
                                   │
                          supersede / deprecate
```

* Writes are append-only. A correction creates a new item with
  `supersedes = previous_id`; the old row is marked `deprecated` and keeps a
  `superseded_by` back-reference.
* Duplicate content in the same scope merges: confidence/importance take the
  maximum, the revision increments and `metadata.confirmations` increases.
* `global` cannot be written directly. The consolidation worker selects
  items with confidence ≥ 0.7 and at least two confirmations and promotes them
  through `service.promote()`.
* Promotions are append-only copies: the source item keeps its original scope
  and the promoted copy records `metadata.promoted_from`.
* `system` is explicit and requires `system_id`; it is not included in the
  default read scopes for ordinary chat users.

## Components

| Module | Responsibility |
|---|---|
| `vira/knowledge/models.py` | `KnowledgeItem`, `Scope`, `KnowledgeStatus`, hashing |
| `vira/knowledge/policy.py` | scope resolution, precedence, permission strings |
| `vira/knowledge/ports.py` | `KnowledgeStore`, `KnowledgeRepository`, `VectorIndex`, `KnowledgeCache`, `KnowledgeQuery`, `Capabilities` |
| `vira/knowledge/store.py` | SQL adapters + shared lifecycle base |
| `vira/knowledge/backends/memory.py` | ephemeral in-memory adapter used by conformance tests |
| `vira/knowledge/factory.py` | config-driven backend/cache selection |
| `vira/knowledge/cache.py` | `NullCache`, `InProcessTtlCache` |
| `vira/knowledge/ranking.py` | backend-neutral score blending |
| `vira/knowledge/service.py` | merged retrieval over knowledge + documents + memories |
| `vira/knowledge/events.py` | durable `knowledge.*` event trail (event-bus bridge) |
| `vira/knowledge/consolidation.py` | promotion policy, consolidation pass and worker adapter |
| `vira/tools/packs/knowledge/tools.py` | `knowledge.search` and `knowledge.write` agent tools |
| `vira/api/routes/knowledge.py` | `/api/v1/knowledge` REST surface and admin/audit routes |

`knowledge.search` merges durable knowledge, uploaded documents and
episodic memory; it replaces the former `vira.knowledge_search` and
`vira.rag_search` tools.

The REST routes call `service.list_items()`, `get_item()`, `delete_item()` and
`revisions()` rather than reading the store directly, so visibility,
organization membership and owner rules stay in one place. `get_store()` remains
the storage accessor used by the service; callers above the service must not
bypass it.

Storage tables: `knowledge_items`, `knowledge_chunks`, `knowledge_events`
(migration 15, mirrored in `vira/identity/auth/postgres_schema.sql`). Chunks reuse
`rag.service.chunk_text` and the existing embedding provider
(`vira/knowledge/memory/embeddings.py`).

## Storage adapters

Only `store.py` contains knowledge SQL. `service.py`, tools and the API use
`KnowledgeQuery` and plain item dicts. The factory selects the backend from
`config.yaml`:

```yaml
knowledge:
  backend: sql        # sql | memory
  cache: memory       # memory | none
  cache_ttl_seconds: 30
  embedding_provider: hash       # hash | ollama
  embedding_model: hashed-256
  embedding_base_url: ""
  embedding_timeout_seconds: 30
```

The provider is configured once at kernel/worker boot. `hash` is dependency-free
and deterministic; `ollama` uses the configured embedding model and records
fallback state if the endpoint fails. Admins can probe the live provider through
`GET /api/v1/knowledge/admin/retrieval-health` (provider, model, dimensions,
latency and fallback state).

### Embedding migration

Switching providers/models requires rebuilding derived vectors:

```text
GET  /api/v1/knowledge/admin/embedding-inventory
POST /api/v1/knowledge/admin/reindex-embeddings
```

The POST enqueues the `embeddings.reindex` worker job (deduplicated) for
`memory`, `knowledge` or `all`. The job pages through source rows, re-embeds
them with the active provider, replaces `memory_embeddings` / `knowledge_chunks`
and reports processed/failed counts. The inventory groups existing rows by
model and dimensions so stale indexes are visible before and after a run. The
Knowledge overview exposes the same action through a **Reindex embeddings**
button.

### Backup and restore of vector indexes

The database backup already contains `memory_embeddings` and
`knowledge_chunks`, but they are derived data and must be verified after a
restore:

```text
GET /api/v1/knowledge/admin/embedding-audit
python -m vira.operations.maintenance.embedding_backup audit [sqlite-file]
python -m vira.operations.maintenance.embedding_backup export index.json.enc --scope all
python -m vira.operations.maintenance.embedding_backup import index.json.enc --replace
```

Exports are Fernet-encrypted with the VIRA master key by default. Use
`--no-encrypt` only for local diagnostics. Imports auto-detect the `enc:v1:`
prefix and decrypt with the same key.

The audit checks vector JSON, declared dimensions, missing vectors, orphan rows
and model groups. The backup drill runs the same audit against the restored
copy and reports `embedding_ok`. Reindex is always the fallback if a restored
index is stale or corrupted.

* `sql` runs on SQLite or PostgreSQL depending on `VIRA_DATABASE_URL`; the
  connection layer already routes both.
* `memory` is ephemeral, non-transactional and exists to prove the contract and
  to serve evaluations.
* `cache: memory` is a per-process TTL cache; every write bumps a generation, so
  invalidation is race-free. Cache entries are never authoritative.
* `Capabilities` (`durable`, `transactions`, `ann`, `fulltext`, `graph`,
  `read_your_writes`) let callers degrade instead of guessing.

Adding a NoSQL or vector-native backend means implementing the ports in
`ports.py` and registering it in `factory.py`. No caller changes. A future
Postgres/pgvector, Qdrant or Mongo adapter must pass
`vira/tests/knowledge/test_knowledge_backends.py`, which runs the same contract against
every backend.

## Retrieval

`service.search()` merges three independently owned sources and annotates every
hit with `_origin` (`knowledge`, `document`, `memory`), `scope`, `status`,
`confidence` and `source`:

1. **knowledge** — `0.7 * cosine + 0.3 * lexical`, multiplied by confidence,
   scope precedence, status weight, importance, recency and usage. Muted items
   are excluded.
2. **documents** — `rag.service.search`, scoped to the user or organization.
3. **memories** — `database.search_memories`, ranked with semantic/lexical
   relevance, importance, recency, use count and explicit feedback.

Search marks returned knowledge rows as used (`use_count`, `last_used_at`).
User-owned items accept feedback through
`POST /api/v1/knowledge/items/{id}/feedback`; `muted` rows disappear from
retrieval, `useful` boosts them and `not_useful` lowers them.

Agents call this through `knowledge.search`. It also covers uploaded documents,
so there is no separate `rag_search` tool.

## Consolidation and extension points

The worker job `knowledge.consolidate` runs `consolidation.consolidate()`, which
expires conversation knowledge, resolves competing claims, evaluates promotion
candidates and promotes eligible items into `global` or an explicit `system`
scope. It is deliberately conservative and auditable.

### Contradiction resolution

Items can declare a semantic claim:

```yaml
metadata:
  claim_key: staging-db-region
  confirmations: 4
```

or `metadata.subject` + `metadata.predicate`. Items with the same claim key in
the same scope are ranked by confidence, confirmations, recency and importance.
A clearly lower-evidence item is deprecated with `superseded_by` pointing at the
winner, and a `knowledge.contradicted` event is recorded. Ties or close evidence
are left alone for review. Explicit `metadata.conflicts_with: <item-id>` links
are also honored. Global and system knowledge are never automatically
deprecated.

Further extension points:

* Replace `default_promotion_policy` with a learned `PromotionPolicy`.
* Subscribe to `knowledge.written`, `knowledge.superseded`,
  `knowledge.deprecated`, `knowledge.promoted` via
  `events.set_event_bus()` for contradiction detection and evidence weighting.
* Swap `store.set_store()` / `factory.create_store()` for a Postgres, pgvector,
  Mongo or Qdrant adapter when scale requires it. Nothing above the ports
  changes.

## Admin and audit surface

Administrators can manage server-scoped knowledge and inspect consolidation:

```text
GET  /api/v1/knowledge/admin/system?system_id=<id>
POST /api/v1/knowledge/admin/system
POST /api/v1/knowledge/admin/consolidate
GET  /api/v1/knowledge/admin/audit?item_id=<id>&limit=100
GET  /api/v1/knowledge/admin/overview
```

`system` and `global` promotion require the administrator role. System
promotion also requires an explicit `system_id`. Audit events come from the
durable `knowledge_events` trail (`written`, `superseded`, `contradicted`,
`deprecated`, `promoted`, `expired`).

The admin overview aggregates knowledge totals by scope/status/kind, most-used
items, detected contradictions, memory counts/usage, mailbox delivery states and
recent knowledge events. The Knowledge console exposes the same data in an
admin-only **overview** tab. It listens to `/api/v1/events/stream` for live
`knowledge.*` events and refreshes the aggregate every 15 seconds as a fallback.
A `KnowledgeEventBridge` tails `knowledge_events` and republishes new rows onto
the event plane, so worker-process consolidation reaches the API stream without
sharing memory. The bridge starts at the current table head to avoid replaying
historical events.

## Testing

* `vira/tests/knowledge/test_knowledge.py` covers service behaviour: migration, scope
  isolation, agent-role gating, deduplication, promotion policy, revision
  chains, organization scope, tools and account export/deletion.
* `vira/tests/knowledge/test_knowledge_backends.py` is the conformance suite. It runs the
  same contract against the SQL and in-memory adapters and checks the factory,
  capability flags and cache invalidation.
