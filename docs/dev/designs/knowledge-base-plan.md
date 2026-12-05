# Knowledge base rebuild plan

Status: implementation in progress.

This plan replaces the aspirational parts of
[`knowledge-base.md`](knowledge-base.md) with a staged, testable path from the
current CRUD-plus-hash-retrieval implementation to a real local-first knowledge
system.

Rules for this work:

- implement each item in the owning module; do not add parallel legacy paths;
- one retrieval contract, one access policy, one vector contract;
- every item ships with focused tests before the next item starts;
- derived data (embeddings, FTS, caches) can always be rebuilt from source rows;
- no client-supplied scope or owner field may bypass authorization.

## Current state

```text
knowledge_items + memories + rag_documents/rag_chunks
  -> 128-dimension hashing vectors in embedding_index (JSON text)
  -> lexical term overlap + 0.5 * cosine
  -> recent-candidate cap (limit x 20)
  -> merged with memory and document results
```

Known gaps addressed by this plan:

- hashing is not semantic; no Ollama or other real embedding provider;
- only the most recent candidates are searched;
- organization/global visibility is incorrect;
- deprecated and muted items are still returned;
- system/global writes, promotions, vector export/import and reindex have no
  admin gate;
- no model/dimension metadata, so provider changes silently corrupt scores;
- vectors are read one row at a time; writes are one transaction per vector;
- no secondary indexes, FTS, ANN, token-aware chunking, or lifecycle jobs;
- the previous design document describes modules that do not exist.

## Plan

### K1 — Retrieval correctness and scope visibility

Status: done.

- [x] add one `KnowledgeAccess` policy used by search and item reads;
- [x] include `personal`, `org`, `global`, `system`, `agent` and
      `conversation` with explicit visibility rules;
- [x] fix organization visibility: shared rows are visible by
      `organization_id`, not by writer `user_id`;
- [x] fix global visibility for rows that have an owner;
- [x] restrict `system` reads to administrators;
- [x] exclude deprecated and user-muted items from results;
- [x] add owner/organization fields to `KnowledgeItem`;
- [x] tests: personal isolation, org peer access, global access, system
      gate, deprecated exclusion, muted exclusion.

Evidence: `vira_server/knowledge/policy.py`, updated search/get/list paths in
`vira_server/knowledge/store.py`, and the new tests in
`vira_server/tests/test_knowledge.py`. Full suite: 327 passed, 10 skipped.

### K2 — Authorization and mutation policy

Status: done.

- [x] admin-only `global`/`system` writes and promotions;
- [x] shared-item correction/deprecation rules: owner or server admin;
      organization peers are read-only;
- [x] organization writes require membership at the HTTP boundary;
- [x] admin-only embedding export/import and reindex;
- [x] audit events for every mutation in `knowledge_events`;
- [x] tests for cross-user and cross-org mutation attempts.

Evidence: `knowledge/policy.py`, `knowledge/service.py`, mutation guards in
`api/routes/knowledge.py` and `api/routes/web_compat.py`, `KnowledgeStore.record_event`
and the migration in `knowledge/migrations.py`. Full suite: 336 passed,
10 skipped.

### K3 — Real embedding provider

Status: done.

- [x] `EmbeddingProvider` contract with batch `embed_batch(texts)`;
- [x] Ollama `/api/embed` provider using `qwen3-embedding:0.6b`;
- [x] provider/model/dimension metadata in the vector store;
- [x] reindex knowledge, memories and documents when the provider changes;
- [x] retrieval health reports the live provider, model, dimensions and latency.

The model is configuration-only, so a future embedding model can replace
`qwen3-embedding:0.6b` by changing `knowledge.embedding_model` and running the
admin reindex. Old-model vectors are ignored until rebuilt.

Evidence: `knowledge/embeddings.py`, `knowledge/migrations.py` v4,
`knowledge/store.py` reindex paths, `api/factories.py`, and
`tests/test_knowledge_embeddings.py`. Full suite: 341 passed, 10 skipped.

### K4 — Vector storage and batching

Status: done.

- [x] store vectors as float32 blobs with model, dimensions and norm;
- [x] batch vector reads with `WHERE item_id IN (...)` in one transaction;
- [x] batch writes for chunks and reindex jobs;
- [x] indexes for scope, owner, organization, status, document and object type;
- [x] no orphan vectors after delete or memory compaction;
- [x] true cosine normalization using stored norms.

Evidence: migration v5 in `knowledge/migrations.py`,
`VectorIndex.vectors_for/upsert_many/delete_many/prune` in
`knowledge/embeddings.py`, batch ingestion and prune paths in
`knowledge/store.py`, and `tests/test_knowledge_embeddings.py`. Full suite:
348 passed, 10 skipped.

### K5 — Hybrid retrieval

Status: done, with exact vector candidates until an ANN backend is added.

- [x] FTS5/BM25 lexical candidates over all rows;
- [x] exact vector candidates over all visible rows (ANN backend is future scale work);
- [x] reciprocal-rank fusion and cross-source fusion for knowledge, memory and documents;
- [x] status, muted, confidence, importance, recency and usage weighting;
- [x] MMR deduplication and token-budgeted context packing.

Evidence: `knowledge/lexical.py`, hybrid search and MMR in
`knowledge/store.py`, source fusion in `knowledge/service.py`, context packing in
`agent/runtime.py`, migration v6 for `last_used_at`, and
`tests/test_knowledge_retrieval.py`. Full suite: 355 passed, 10 skipped.

### K6 — Ingestion and chunking

Status: done.

- [x] token-aware, structure-aware chunking with heading/page metadata;
- [x] content hashes, document versions and duplicate detection;
- [x] async embedding jobs with retries through the operations worker;
- [x] streaming multipart uploads, size limits and optional OCR fallback;
- [x] strict binary detection instead of latin-1 fallback.

Evidence: `knowledge/chunking.py`, `knowledge/ingest.py`, migration v7 and
`DocumentStore.ingest` in `knowledge/store.py`, the upload route in
`api/routes/knowledge.py`, and `tests/test_knowledge_ingestion.py`. Full suite:
364 passed, 10 skipped.

### K7 — Memory lifecycle

Status: done except LLM summarization, which remains an optional follow-up.

- [x] automatic episode capture from successful runs;
- [x] type-aware summarization (LLM-generated summaries are a future enhancement);
- [x] semantic compaction using content hashes and vector similarity;
- [x] conversation/episode TTL and long-term decay;
- [x] deduplication and canonical-key contradiction handling.

Evidence: migration v8, `MemoryStore` lifecycle in `knowledge/store.py`,
`KnowledgeService.capture_run`, the post-run hook in `agent/service.py`, and
`tests/test_knowledge_memory.py`. Full suite: 372 passed, 10 skipped.

### K8 — Evaluation and operations

Status: done.

- [x] golden query set with expected item IDs;
- [x] recall@k, MRR, false-positive rate and p50/p95 latency;
- [x] embedding inventory and reindex/job status in the console;
- [x] persisted evaluation runs for provider/model comparison before switching
      the default.

Evidence: `knowledge/evaluation.py`, evaluation persistence in
`knowledge/store.py`, admin routes in `api/routes/knowledge.py`, the inventory
and evaluation panels in `KnowledgePage.tsx`, and
`tests/test_knowledge_evaluation.py`. Full suite: 378 passed, 10 skipped.

## K1 implementation notes

New module:

```text
vira_server/knowledge/policy.py
```

Contract:

```python
class KnowledgeAccess:
    user_id: int | None
    organization_id: str | None
    is_admin: bool
```

Visibility:

| Scope | Visible when |
|---|---|
| `personal` | `user_id` matches |
| `org` | `organization_id` matches |
| `global` | always |
| `system` | `is_admin` |
| `agent` | owner matches until stable agent scope ids exist |
| `conversation` | owner matches until conversation scope ids exist |

`KnowledgeQuery` gains `organization_id` and `is_admin` visibility behaviour
through the policy. Routes set `is_admin` from the authenticated principal;
tools and the agent runtime use the same principal.

Search also adds:

```sql
status <> 'deprecated'
AND NOT EXISTS (
  SELECT 1 FROM knowledge_feedback f
  WHERE f.item_id = knowledge_items.item_id
    AND f.user_id = ?
    AND f.muted = 1
)
```

No client request field can set `is_admin`.

## Retrieval quality follow-up

### K9 — ANN, reranking and LLM memory summaries

Status: done.

- [x] optional SQLite `sqlite-vec` ANN candidate index with exact fallback;
- [x] optional Ollama listwise reranker over fused candidates;
- [x] LLM-generated memory summaries with extractive fallback;
- [x] inventory and evaluation expose ANN/reranker state.

Measured on the 21-query golden set with `qwen3-embedding:0.6b` and the
`qwen3.5:9b` reranker:

```text
without reranker: recall@8 0.9048, MRR 0.8631, p50 24.9 ms, p95 29.4 ms
with reranker:    recall@8 1.0000, MRR 1.0000, p50 320.5 ms, p95 934.8 ms
```

Evidence: `knowledge/ann.py`, `knowledge/reranker.py`, summarizer attachment in
`api/app.py`, inventory fields in `knowledge/service.py`, and the new ANN,
reranker and summary tests. Full suite: 390 passed, 10 skipped.

### K10 — Maturity follow-up

Status: done.

- [x] committed golden-query dataset and `knowledge-eval` CLI;
- [x] reranker enabled in the default config and measured against the golden set;
- [x] pgvector ANN backend for PostgreSQL with sqlite-vec and exact fallbacks;
- [x] durable embedding retries for knowledge and memory writes;
- [x] scheduled memory compaction in the worker;
- [x] retrieval metrics and knowledge alert thresholds.

Evidence: `knowledge/data/golden_queries.json`,
`cli/knowledge_eval.py`, pgvector support in `knowledge/ann.py`, embedding
retry jobs in `knowledge/service.py`, worker compaction in
`operations/worker.py`, and metrics/alerts wiring in `api/app.py` and
`operations/service.py`. Full suite: 390 passed, 10 skipped.

Design rules:

- the vector store remains the source of truth; ANN is derived and rebuildable;
- the exact vector path remains the fallback and conformance path;
- reranking is opt-in so local latency stays predictable;
- memory summaries never block capture and always fall back to deterministic
  summaries when the LLM is unavailable.

## Server hardening follow-up

### K11 — Agent ownership, auth limits, sandbox and console contracts

Status: done.

- [x] agent definitions have an owner; non-owners cannot list, update, run or delete another user's agent;
- [x] schedules use the schedule owner, ignore client-supplied `input.user_id`, and validate agent ownership;
- [x] generic API rate limiting with `api_rate_limit_per_minute`;
- [x] the `host` sandbox backend is removed; only bubblewrap is accepted;
- [x] knowledge list endpoints are normalized in the web console instead of returning empty tabs;
- [x] tests for ownership isolation, schedule identity, rate limiting and sandbox removal.

Note: removing the host backend means sandboxed shell tools require a runtime
that permits unprivileged user namespaces. The current Docker container does not
allow this, so shell/sandbox tools return an unavailable error until the
container runtime or sandbox sidecar is configured accordingly.
