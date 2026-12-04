# Proactive schedules

VIRA can run any registered agent on a schedule, not only when you send a chat
message. Schedules are opt-in, user-scoped and durable across restarts.

VIRA ships `ChatAgent` (`agent_id: chatbot`) as the general primary, an
implementation-focused `build` profile, a read-only `plan` profile and a
deterministic `CuratorAgent` (`agent_id: curator`). Research, analysis, writing
and personal-assistant roles are subagent-only presets used through delegation.
Any registered agent can be scheduled through the same API.

## Where results appear

- **Dashboard → Inbox**: unread results, schedule create/edit/pause/delete,
  run-now and run history.
- **VIRA Companion**: notifications and schedule management.
- **API**:
  - `GET /api/v1/notifications`
  - `GET /api/v1/agent-schedules`
  - `GET /api/v1/agent-schedules/{id}/runs`

## Create a schedule

```bash
curl -X POST http://localhost:8000/api/v1/agent-schedules \
  -H "Content-Type: application/json" \
  -d '{
    "agent_id": "chatbot",
    "name": "Daily check-in",
    "message": "Summarise anything I should know today.",
    "schedule_type": "daily",
    "time_of_day": "08:00",
    "timezone": "UTC"
  }'
```

Schedules support daily, weekly and interval cadences, quiet hours, delivery
channels, pause/resume, run-now and durable run history.

## Delivery and safety

- In-app notifications are immediate.
- Optional webhook or push-relay delivery uses the notification retry queue.
- Scheduled runs use the same user/device scopes, tool permissions, approvals
  and audit trail as chat.
- Disabling or deleting a schedule stops future runs.
