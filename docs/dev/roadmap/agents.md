# Agent roadmap

Status: retired — VIRA ships only `ChatAgent`.

The five daily-use agents (Morning Brief, Focus Coach, Second Brain, Chief of
Staff and Household) and the built-in Markdown specialist definitions were
removed from the server. Their scheduling, notification and persistence
primitives remain available as generic platform features.

Current model:

- `ChatAgent` is the only shipped agent.
- Users can register their own agents through `config.yaml`.
- Markdown definitions under `vira/agent/definitions/` are no longer shipped,
  but the definition/delegation mechanism remains for extensions.
- Proactive schedules still run any registered agent; see
  [proactive schedules](../../user/proactive-agents.md).

Related: [Agent design](../architecture/agent-design.md),
[Agent engine](agent-engine.md), [Server roadmap](server.md).
