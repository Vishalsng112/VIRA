# Web console

Status: Vite + Preact + TypeScript app served by FastAPI.

The browser surface is a chat-first workspace with an operations mode, not the
old hash-routed dashboard. Source lives in `vira/web/frontend/`; the built app
lives in `vira/web/static/app/`.

## Routes

| Path | Surface |
|---|---|
| `/login`, `/setup`, `/forgot` | Auth flows in the same app shell |
| `/app/chat` | Chat, conversations, streaming, run inspector |
| `/app/agents` | Agent definitions, prompt versions, diff and rollback |
| `/app/tools` | Tool catalog and recent calls |
| `/app/knowledge` | Knowledge items, documents and memories |
| `/app/automations` | Workflows, schedules and jobs |
| `/app/devices` | Fleet and device insight |
| `/app/operations` | Kernel health, components, conformance and alerts |
| `/app/settings` | Account, theme, models and configuration |

Server routes serve `static/app/index.html`; the client router selects the page.
`/dashboard` and `/chat` redirect into the app.

## Build

```bash
cd vira/web/frontend
npm ci
npm run build
```

Commit the generated `vira/web/static/app/` assets so a checkout does not need
Node.js to run the server.

## Design rules

- GitHub Primer-inspired Bento system: flat surfaces, 1px borders, compact
  radii, neutral grays and restrained blue/green accents.
- Appearance follows `prefers-color-scheme` by default; System, Light and Dark
  are selectable in Settings.
- Chat is the default surface.
- Every resource has a URL under `/app/*`.
- `Cmd/Ctrl+K` opens the command palette.
- The run inspector is always visible beside chat on wide screens. Pending tool
  approvals open a blocking dialog in the chat window and remain as cards in
  the inspector. The dialog shows the proposed exact resource and folder
  coverage and lets the user choose this call, this run, this conversation,
  this project or a persistent grant. The console also polls the approval queue
  while a run is active, so a delayed stream event cannot leave a run blocked
  without a visible decision.
- The Permissions page lists scoped grants and supports owner/admin revocation.
- Operations and agent administration require the admin role.
- No secrets or raw prompts are rendered outside admin views.
