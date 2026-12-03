# Agent messaging and durable mailbox

VIRA agents can send messages to one agent, a selected set of agents, or every
agent subscribed to an event type. Messages are persisted in the normal VIRA
database and mirrored onto the in-process agent bus for low-latency delivery.

## Send

```python
class Planner(BaseAgent):
    async def execute(self, request):
        await self.send_event(
            "agent.research.request",
            {"topic": "battery", "reply_to": self.agent_id},
            target_agent_ids=["researcher"],
        )
```

- `target_agent_ids=["researcher"]` — targeted delivery.
- `target_agent_ids=["a", "b"]` — fan-out to selected agents.
- `target_agent_ids=None` — broadcast to agents subscribed to the event type.
- `exclude_sender=True` (default) — the sender is removed from the recipients.
- The message ID is returned and can be stored for correlation.

## Receive and acknowledge

Recipients declare the event types they handle:

```python
class Researcher(BaseAgent):
    subscribed_events = ["agent.research.request"]

    async def execute(self, request):
        message = request.event
        ...
        self.ack_message(message.message_id)
```

The scheduler acknowledges a durable message automatically after
`agent.handle()` succeeds, and records a failure if handling raises. Use
`self.agent_inbox()` to inspect persisted messages and delivery state.

## Request / reply

```python
reply = await self.request_event(
    "agent.research.request",
    {"topic": "battery"},
    target_agent_ids=["researcher"],
    timeout=30,
)
if reply is not None:
    answer = reply.data
```

The responder replies with `reply_to` set to the request message ID:

```python
await self.send_event(
    "agent.research.result",
    {"answer": "..."},
    target_agent_ids=[request.input["reply_to"]],
    reply_to=request.event.message_id,
)
```

## Delivery model

- Messages and per-recipient delivery rows are stored in
  `agent_messages` / `agent_message_deliveries`.
- Status values are `pending`, `delivered`, `acked`, `failed` and `expired`.
- Local recipients are notified immediately on the in-process bus and
  acknowledged after the agent handles the event.
- Targeted messages for agents hosted by another process remain `pending`; the
  mailbox poller in the owning process delivers them.
- Broadcast recipients are resolved from the current agent directory at send
  time.
- `agent_mailbox.retention_days` and `poll_interval_seconds` are configurable.

## Guarantees and limits

This is a durable local-first mailbox, not a distributed task queue. It does
not yet provide cross-host broadcast discovery, exactly-once processing,
dead-letter routing or a webhook transport. Those are deployment-layer concerns;
agent code should treat message handling as idempotent where side effects
matter.
