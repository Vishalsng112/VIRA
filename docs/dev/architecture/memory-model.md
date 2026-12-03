# Memory, knowledge and context model

VIRA separates what an agent is working on from what it remembers and what the
system knows.

| Layer | Question | Store | Scope |
|---|---|---|---|
| Working context | What is in this run? | messages, run events, compaction | run/conversation |
| Episodic memory | What happened or what does this user prefer? | `memories` | user + optional agent/conversation/device |
| Procedural memory | What worked or failed for this agent role? | knowledge kind `procedure` / scope `agent` | user + stable agent role |
| Personal knowledge | What is durably true about this user? | knowledge scope `personal` | user |
| Organization knowledge | What is true for this organization? | knowledge scope `org` | organization |
| System knowledge | What is true about this VIRA server? | knowledge scope `system` | server/system id |
| Global knowledge | What should every agent know? | knowledge scope `global` | all users/agents |
| Documents | What source material was imported? | `rag_documents` | user/organization |

## Memory

`memories` is the episodic layer. Rows carry `user_id`, optional `agent_id`,
`conversation_id`, `device_id`, `memory_type`, importance, TTL and feedback.
`MemoryManager` requires a user id; system facts belong in knowledge, not in
`memories.user_id IS NULL`.

Supported memory kinds are defined in `vira/core/memory_types.py`:

`long_term`, `short_term`, `preference`, `fact`, `episode`, `lesson`, `task`,
`summary`, `system`.

`lesson` remains a valid memory kind for compatibility, but agent
self-improvement now writes `procedure` knowledge in scope `agent` under the
stable agent role. Runtime agent ids are not used as durable long-term memory
keys.

## Knowledge

Knowledge is semantic memory. It is append-only and revisioned, with confidence,
statuses, provenance, expiry and promotion. Scopes are implemented in
`vira/knowledge/models.py` and `vira/knowledge/policy.py`:

- `conversation` — short-lived working knowledge.
- `personal` — user-private knowledge.
- `agent` — reusable knowledge for one agent role for one user.
- `org` — organization knowledge.
- `system` — VIRA's operational self-model for one server.
- `global` — curated knowledge for every agent and user.

`global` is written only through promotion. `system` is explicit, server-scoped
and not included in a normal user's retrieval scopes.

## Context assembly

`ContextAssembler` retrieves a bounded, task-relevant slice before the native
loop starts:

- episodic memories for the user and current agent;
- personal, agent-role, conversation, org and global knowledge;
- system knowledge only when explicitly enabled and scoped by `system_id`.

Retrieved material is rendered inside
`<retrieved_context trust="untrusted">` and capped by `context_max_chars`,
`context_memory_chars` and `context_knowledge_chars`. Conversation history,
tool results and compaction remain owned by `NativeLoop`.

## Retention, export and deletion

- **Working context** is discarded with the run/conversation retention window.
- **Episodic memory** uses `expires_at`; `retention.purge` calls
  `compact_memories`, and account export/deletion reads or removes only the
  requesting user's rows.
- **Knowledge** conversation-scoped items expire in consolidation. User-owned
  personal/agent/org items are included in account export and deleted with the
  account. `global` and `system` knowledge is not user-owned and is managed by
  administrators.
- **Agent mailbox** rows record actor user and device provenance. Account
  export/deletion includes messages authored by that user, and
  `retention.purge` removes messages older than
  `agent_mailbox.retention_days`.
- **System/global knowledge** is never deleted by ordinary account deletion;
  admins delete items explicitly or run a configured retention policy.

## Lifecycle

```text
working context
  -> episodic memory
  -> personal / agent / org knowledge
  -> consolidation and promotion
  -> global / system knowledge
```

The consolidation worker turns repeated, confident, cross-context evidence into
durable global or system knowledge. Duplicate writes increment confirmation
counts; eligible items are promoted append-only with `metadata.promoted_from`
provenance. The source item remains in its original scope.

Competing claims can declare `metadata.claim_key` (or subject/predicate) or
`metadata.conflicts_with`. Consolidation compares evidence and deprecates a
clear loser with `superseded_by`; close calls are kept for review. Global and
system knowledge are never automatically deprecated.
