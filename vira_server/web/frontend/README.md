# VIRA Console frontend

Chat-first VIRA web UI, served by FastAPI from `vira_server/web/static/app/`.

## Development

```bash
cd vira_server/web/frontend
npm install
npm run dev      # Vite on :5173, proxy /api to :8000
```

## Build

```bash
npm run build
```

The build writes:
- `vira_server/web/static/app/index.html`
- `vira_server/web/static/app/assets/*`

FastAPI serves `index.html` for `/login`, `/setup`, `/forgot`, `/app` and
`/app/*`. The client router selects Chat, Agents, Tools, Knowledge,
Automations, Devices, Operations or Settings.

## Structure

| Path | Purpose |
|---|---|
| `src/app.tsx` | shell, navigation, command palette, auth gate |
| `src/api.ts` | fetch wrapper and NDJSON chat stream |
| `src/router.ts` | history-based routing |
| `src/pages/ChatPage.tsx` | conversations, streaming, run inspector |
| `src/pages/AgentsPage.tsx` | definitions, prompt versions, rollback |
| `src/pages/ToolsPage.tsx` | tool catalog and recent calls |
| `src/pages/KnowledgePage.tsx` | knowledge, documents and memories |
| `src/pages/AutomationsPage.tsx` | workflows, schedules and jobs |
| `src/pages/DevicesPage.tsx` | fleet and device insight |
| `src/pages/OperationsPage.tsx` | kernel health, components and conformance |
| `src/pages/SettingsPage.tsx` | account, theme, models and config |

Commit the built `static/app/` output with source changes so a server checkout
does not need Node.js.
