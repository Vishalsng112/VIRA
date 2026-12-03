# Framework map

This page is the fastest way to see how the running framework fits together.
It is **generated from the code**, not maintained by hand: the component list,
capabilities and requirements come from the live kernel manifests, agents come
from `config.yaml`, and route groups come from `vira/api/route_plane.py`.

```bash
python3 scripts/framework_map.py            # regenerate diagrams + page
python3 scripts/framework_map.py --check    # CI: fail when stale
```

![VIRA framework map](framework-map.svg)

## How to read the map

| Plane | Owns | Code |
|---|---|---|
| Clients | Browser UI, Flutter device app, external MCP/HTTP clients | `vira/web/static/`, `client/` |
| HTTP edge | Versioned API, HTML pages, liveness, chat run polling/streams | `vira/api/` |
| Kernel control | Supervisor, event bus, policy, scheduler, state, metrics | `vira/platform/kernel/` |
| Services | Tool, memory, knowledge, RAG, insights, workflow, jobs, agent runtime | `vira/*/component.py`, `vira/tools/core/service.py` |
| Tool providers | `web`, `workspace`, `runtime`, `database`, `vira` tool packs | `vira/tools/packs/` |
| Agent plane | Agent directory, router, scheduler and per-agent components | `vira/agent/plane/` |
| Agent runtime | LLM calls, tool execution, memory, history, cancellation | `vira/agent/runtime/` |
| State | SQLite, workspaces, checkpoints, external LLM providers | `vira/identity/auth/database.py`, `data/` |

The supervisor is the only owner of lifecycle. Chat, schedules, plugins and the
API all reach agents through the same plane; nothing bypasses it.

## Chat run lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant U as User (web/Flutter)
    participant A as FastAPI /api/v1
    participant D as Dispatcher
    participant R as AgentRouter
    participant C as ChatAgent
    participant L as NativeLoop
    participant T as ToolService

    U->>A: POST /api/v1/chat/runs
    A->>A: validate auth, idempotency, create run
    A-->>U: 202 queued + run_id
    A->>D: publish user.message
    D->>R: route by agent_id or default
    R->>C: component run (epoch scoped)
    C->>L: native tool loop
    L->>T: tool call
    T-->>L: structured result
    L-->>C: final answer
    C-->>D: agent.response
    D-->>A: run update
    U->>A: GET /api/v1/chat/runs/{id}
    A-->>U: status + response
```

## Agent stack

```mermaid
classDiagram
    class BaseAgent {
        +TaskRequest request
        +TaskResult result
        +lifecycle hooks
        +toolbox / memory / knowledge
    }
    class LLMAgent {
        +prompt assembly
        +native tool engine
        +delegation / lessons
    }
    class ConversationalAgent {
        +history
        +agent.response events
    }
    class ChatAgent {
        +default agent
        +chat webpage
    }
    class NativeLoop {
        +native tool calls
        +parallel safe calls
        +compaction / budgets
    }
    BaseAgent <|-- LLMAgent
    LLMAgent <|-- ConversationalAgent
    ConversationalAgent <|-- ChatAgent
    LLMAgent --> NativeLoop
```

## Tool call path

```mermaid
flowchart LR
    A["Agent selects a tool"] --> B["Toolbox<br/>allow/deny · pinned · MCP"]
    B --> C["ToolService<br/>catalog + executor"]
    C --> D{"Policy decision"}
    D -->|allow| E["Tool pack<br/>web · workspace · runtime · database · vira"]
    D -->|ask| F["Approval queue"]
    F --> E
    D -->|deny| G["Denied result<br/>fed back to model"]
    E --> H["Audit row + tool result"]
    H --> A
```

## Generated component graph

The diagrams below are regenerated from the running component model. Re-run
the script after adding, removing or re-wiring a component so the map cannot
drift from the code.

![VIRA component graph](framework-components.svg)

<!-- BEGIN GENERATED FRAMEWORK MAP -->

<!-- This block is written by scripts/framework_map.py. -->

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Inter, Segoe UI, sans-serif", "fontSize": "16px", "primaryColor": "#eef2ff", "primaryBorderColor": "#4f46e5", "primaryTextColor": "#111827", "lineColor": "#64748b", "clusterBkg": "#f8fafc", "clusterBorder": "#cbd5e1"}}}%%
flowchart TB
  subgraph clients["Clients"]
    browser["Web UI<br/>chat · dashboard · setup"]
    link["VIRA Link<br/>Flutter device app"]
    mcpclient["MCP / external<br/>HTTP clients"]
  end
  subgraph edge["HTTP edge · FastAPI"]
    api["/api/v1 route plane<br/>26 route groups"]
    pages["HTML pages<br/>+ /livez"]
    runs["Chat runs<br/>submit · poll · stream · cancel"]
  end
  subgraph kernel["Kernel control plane"]
    sup["ComponentSupervisor<br/>ordered start · drain · stop"]
    bus["EventBus + Dispatcher<br/>policy · durable outbox"]
    safety["Policy + approvals<br/>redaction · audit"]
    control["Scheduler · state<br/>context · metrics"]
  end
  subgraph services["Core services · live manifests"]
    service_layer["<b>10 supervised services</b><br/>agent_runtime · health · insights<br/>jobs · knowledge · logger<br/>memory · rag · tool<br/>workflow"]
  end
  subgraph providers["Tool providers · live manifests"]
    provider_layer["<b>7 tool packs</b><br/>database · knowledge · sandbox · shell · vira · web · workspace"]
  end
  subgraph agents["Agent plane"]
    plane["AgentPlane<br/>directory · router · scheduler"]
    agent_layer["<b>2 configured agents</b><br/>Chatbot · Curator"]
    profiles["Markdown profiles<br/>0 definitions"]
    proactive["Proactive schedules"]
  end
  subgraph runtime["Agent runtime"]
    rt["AgentRuntime<br/>context · history · cancellation"]
    llm["LLMManager<br/>Ollama · OpenAI · Anthropic"]
    tools["ToolService<br/>catalog · executor · MCP"]
  end
  subgraph data["State and storage"]
    db[("SQLite<br/>users · runs · events · memory")]
    files[("Workspaces<br/>sandboxed files")]
    checkpoints[("Checkpoints<br/>durable runs/workflows")]
    external["LLM providers<br/>local or hosted"]
  end
  browser --> api
  link --> api
  mcpclient --> api
  api --> pages
  api --> runs
  api --> sup
  runs --> bus
  sup --> bus
  bus --> safety
  bus --> control
  sup --> service_layer
  service_layer --> agent_layer
  sup --> plane
  plane --> agent_layer
  plane --> profiles
  proactive --> plane
  agent_layer --> rt
  rt --> llm
  rt --> tools
  rt --> service_layer
  tools --> provider_layer
  llm --> external
  service_layer --> db
  rt --> db
  rt --> files
  control --> checkpoints
  classDef client fill:#ecfeff,stroke:#0891b2,color:#164e63;
  classDef edge fill:#eef2ff,stroke:#4f46e5,color:#312e81;
  classDef kernel fill:#fef2f2,stroke:#dc2626,color:#7f1d1d;
  classDef service fill:#f0fdf4,stroke:#16a34a,color:#14532d;
  classDef provider fill:#fffbeb,stroke:#d97706,color:#78350f;
  classDef agent fill:#faf5ff,stroke:#9333ea,color:#581c87;
  classDef runtime fill:#f0f9ff,stroke:#0284c7,color:#0c4a6e;
  classDef data fill:#f8fafc,stroke:#475569,color:#0f172a;
  class browser,link,mcpclient client;
  class api,pages,runs edge;
  class sup,bus,safety,control kernel;
  class service_layer service;
  class provider_layer provider;
  class plane,agent_layer,profiles,proactive agent;
  class rt,llm,tools runtime;
  class db,files,checkpoints,external data;
```

### Component capabilities

Each dotted edge is a declared requirement resolved through the kernel
capability registry. Isolated nodes expose capabilities without requiring
another component.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Inter, Segoe UI, sans-serif", "fontSize": "15px", "primaryColor": "#eef2ff", "primaryBorderColor": "#4f46e5", "primaryTextColor": "#111827", "lineColor": "#64748b", "clusterBkg": "#f8fafc", "clusterBorder": "#cbd5e1"}}}%%
flowchart LR
  subgraph services["Services"]
    svc_service_agent_runtime["service.agent_runtime<br/><small>agent.control, agent.runtime</small>"]
    svc_service_health["service.health<br/><small>health</small>"]
    svc_service_insights["service.insights<br/><small>insights</small>"]
    svc_service_jobs["service.jobs<br/><small>jobs</small>"]
    svc_service_knowledge["service.knowledge<br/><small>knowledge.read, knowledge.persist, knowledge.admin</small>"]
    svc_service_logger["service.logger<br/><small>event.logger</small>"]
    svc_service_memory["service.memory<br/><small>memory</small>"]
    svc_service_rag["service.rag<br/><small>rag</small>"]
    svc_service_tool["service.tool<br/><small>tool.catalog, tool.invoke</small>"]
    svc_service_workflow["service.workflow<br/><small>workflow</small>"]
  end
  subgraph providers["Tool providers"]
    tool_toolprovider_database["toolprovider.database<br/><small>database.account_summary, database.examples, database.query, +2 more</small>"]
    tool_toolprovider_knowledge["toolprovider.knowledge<br/><small>knowledge.search, knowledge.write</small>"]
    tool_toolprovider_sandbox["toolprovider.sandbox<br/><small>sandbox.archive, sandbox.configure, sandbox.copy, +17 more</small>"]
    tool_toolprovider_shell["toolprovider.shell<br/><small>shell.job, shell.run</small>"]
    tool_toolprovider_vira["toolprovider.vira<br/><small>vira.chat_statistics, vira.context, vira.insights, +1 more</small>"]
    tool_toolprovider_web["toolprovider.web<br/><small>web.browse, web.research, web.search</small>"]
    tool_toolprovider_workspace["toolprovider.workspace<br/><small>workspace.edit_file, workspace.glob, workspace.list_directory, +4 more</small>"]
  end
  svc_service_workflow -.->|agent.runtime| svc_service_agent_runtime
  tool_toolprovider_database -.->|tool.catalog| svc_service_tool
  tool_toolprovider_knowledge -.->|tool.catalog| svc_service_tool
  tool_toolprovider_sandbox -.->|tool.catalog| svc_service_tool
  tool_toolprovider_shell -.->|tool.catalog| svc_service_tool
  tool_toolprovider_vira -.->|tool.catalog| svc_service_tool
  tool_toolprovider_web -.->|tool.catalog| svc_service_tool
  tool_toolprovider_workspace -.->|tool.catalog| svc_service_tool
  classDef service fill:#f0fdf4,stroke:#16a34a,color:#14532d;
  classDef provider fill:#fffbeb,stroke:#d97706,color:#78350f;
  class svc_service_agent_runtime,svc_service_health,svc_service_insights,svc_service_jobs,svc_service_knowledge,svc_service_logger,svc_service_memory,svc_service_rag,svc_service_tool,svc_service_workflow service;
  class tool_toolprovider_database,tool_toolprovider_knowledge,tool_toolprovider_sandbox,tool_toolprovider_shell,tool_toolprovider_vira,tool_toolprovider_web,tool_toolprovider_workspace provider;
```

### Live component manifest

| Component | Kind | Provides | Requires |
|---|---|---|---|
| `service.agent_runtime` | service | `agent.control`<br/>`agent.runtime` | — |
| `service.health` | service | `health` | — |
| `service.insights` | service | `insights` | — |
| `service.jobs` | service | `jobs` | — |
| `service.knowledge` | knowledge | `knowledge.read`<br/>`knowledge.persist`<br/>`knowledge.admin` | — |
| `service.logger` | service | `event.logger` | — |
| `service.memory` | memory | `memory` | — |
| `service.rag` | service | `rag` | — |
| `service.tool` | service | `tool.catalog`<br/>`tool.invoke` | — |
| `service.workflow` | workflow | `workflow` | `agent.runtime` |
| `toolprovider.database` | tool_provider | `database.account_summary`<br/>`database.examples`<br/>`database.query`<br/>`database.schema`<br/>`database.tables` | `tool.catalog` |
| `toolprovider.knowledge` | tool_provider | `knowledge.search`<br/>`knowledge.write` | `tool.catalog` |
| `toolprovider.sandbox` | tool_provider | `sandbox.archive`<br/>`sandbox.configure`<br/>`sandbox.copy`<br/>`sandbox.create`<br/>`sandbox.delete`<br/>`sandbox.destroy`<br/>`sandbox.info`<br/>`sandbox.install`<br/>`sandbox.job_kill`<br/>`sandbox.jobs`<br/>`sandbox.list`<br/>`sandbox.move`<br/>`sandbox.read`<br/>`sandbox.restore`<br/>`sandbox.sandboxes`<br/>`sandbox.search`<br/>`sandbox.stat`<br/>`sandbox.usage`<br/>`sandbox.write`<br/>`sandbox.write_many` | `tool.catalog` |
| `toolprovider.shell` | tool_provider | `shell.job`<br/>`shell.run` | `tool.catalog` |
| `toolprovider.vira` | tool_provider | `vira.chat_statistics`<br/>`vira.context`<br/>`vira.insights`<br/>`vira.verify` | `tool.catalog` |
| `toolprovider.web` | tool_provider | `web.browse`<br/>`web.research`<br/>`web.search` | `tool.catalog` |
| `toolprovider.workspace` | tool_provider | `workspace.edit_file`<br/>`workspace.glob`<br/>`workspace.list_directory`<br/>`workspace.make_directory`<br/>`workspace.read_file`<br/>`workspace.search_files`<br/>`workspace.write_file` | `tool.catalog` |

| Agent | Class | ID |
|---|---|---|
| Chatbot | `ChatAgent` | `chatbot` |
| Curator | `CuratorAgent` | `curator` |

<!-- END GENERATED FRAMEWORK MAP -->
