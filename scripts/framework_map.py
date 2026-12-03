#!/usr/bin/env python3
"""Generate the VIRA framework map from the live component model.

The component graph is not hand-maintained.  This script instantiates the
kernel host just far enough to register the core components, then reads the
component manifests (ids, kinds, capabilities and requirements) together with
``config.yaml`` agents and the HTTP route prefixes.

Outputs
-------
``docs/dev/architecture/framework-map.svg``
    Standalone, printable diagram of the whole framework.
``docs/dev/architecture/framework-map.md``
    The human-readable page.  Only the block between the ``GENERATED`` markers
    is rewritten; the surrounding explanation and sequence diagrams are edited
    by hand.

Usage
-----
    python3 scripts/framework_map.py             # write both files
    python3 scripts/framework_map.py --check     # fail if outputs are stale
    python3 scripts/framework_map.py --no-render # write Mermaid, skip SVG

Rendering uses ``@mermaid-js/mermaid-cli`` through ``npx`` when available.
Without it, the Mermaid source is still written and only the SVG is skipped.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DOC = ROOT / "docs" / "dev" / "architecture" / "framework-map.md"
SVG = ROOT / "docs" / "dev" / "architecture" / "framework-map.svg"
SVG_COMPONENTS = (ROOT / "docs" / "dev" / "architecture"
                  / "framework-components.svg")
START = "<!-- BEGIN GENERATED FRAMEWORK MAP -->"
END = "<!-- END GENERATED FRAMEWORK MAP -->"


# --------------------------------------------------------------- collection
def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", value).strip("_")


def _agent_configs() -> List[Dict[str, Any]]:
    path = ROOT / "config.yaml"
    if not path.is_file():
        return []
    try:
        import yaml
    except ImportError:  # pragma: no cover - PyYAML is a runtime dependency
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    agents = data.get("agents") or []
    return [item for item in agents if isinstance(item, dict)]


def _route_prefixes() -> List[str]:
    path = ROOT / "vira" / "api" / "route_plane.py"
    if not path.is_file():
        return []
    source = path.read_text(encoding="utf-8")
    prefixes = re.findall(r'"(/api/v1[^"]*)"', source)
    # Keep first occurrence, preserve order.
    return list(dict.fromkeys(prefixes))


def _profiles() -> List[str]:
    directory = ROOT / "vira" / "agent" / "definitions"
    if not directory.is_dir():
        return []
    return sorted(path.stem for path in directory.glob("*.md"))


def collect() -> Dict[str, Any]:
    # Import lazily so --help stays cheap.
    from vira.kernel.host import KernelHost

    host = KernelHost()
    host._register_core_modules()
    manifests = host.supervisor.registry.manifests()

    components = []
    for component_id, manifest in sorted(manifests.items()):
        components.append({
            "id": component_id,
            "kind": str(getattr(manifest, "kind", "component")),
            "provides": list(manifest.capability_names()),
            "requires": [item.id for item in manifest.requires],
            "events": list(manifest.consumes_events),
        })

    return {
        "components": components,
        "agents": _agent_configs(),
        "routes": _route_prefixes(),
        "profiles": _profiles(),
    }


# ------------------------------------------------------------------ mermaid
def _node_id(prefix: str, value: str) -> str:
    return f"{prefix}_{_slug(value)}"


def _short(items: Sequence[str], limit: int = 4) -> str:
    if not items:
        return ""
    shown = list(items[:limit])
    if len(items) > limit:
        shown.append(f"+{len(items) - limit} more")
    return ", ".join(shown)


def _overview_mermaid(model: Dict[str, Any]) -> str:
    components = model["components"]
    services = [item for item in components if item["kind"] != "tool_provider"]
    providers = [item for item in components if item["kind"] == "tool_provider"]
    agents = [item for item in model["agents"] if item.get("enabled", True)]
    service_names = [item["id"].removeprefix("service.") for item in services]
    provider_names = [item["id"].removeprefix("toolprovider.") for item in providers]
    agent_names = [str(item.get("name") or item.get("agent_id")) for item in agents]

    def lines_of(values: Sequence[str], per_line: int = 3) -> List[str]:
        rows = []
        for index in range(0, len(values), per_line):
            rows.append(" · ".join(values[index:index + per_line]))
        return rows

    lines: List[str] = []
    add = lines.append
    add('%%{init: {"theme": "base", "themeVariables": {'
        '"fontFamily": "Inter, Segoe UI, sans-serif", '
        '"fontSize": "16px", "primaryColor": "#eef2ff", '
        '"primaryBorderColor": "#4f46e5", "primaryTextColor": "#111827", '
        '"lineColor": "#64748b", "clusterBkg": "#f8fafc", '
        '"clusterBorder": "#cbd5e1"}}}%%')
    add("flowchart TB")
    add('  subgraph clients["Clients"]')
    add('    browser["Web UI<br/>chat · dashboard · setup"]')
    add('    link["VIRA Link<br/>Flutter device app"]')
    add('    mcpclient["MCP / external<br/>HTTP clients"]')
    add("  end")
    add('  subgraph edge["HTTP edge · FastAPI"]')
    add('    api["/api/v1 route plane<br/>' + f'{len(model["routes"])} route groups"]')
    add('    pages["HTML pages<br/>+ /livez"]')
    add('    runs["Chat runs<br/>submit · poll · stream · cancel"]')
    add("  end")
    add('  subgraph kernel["Kernel control plane"]')
    add('    sup["ComponentSupervisor<br/>ordered start · drain · stop"]')
    add('    bus["EventBus + Dispatcher<br/>policy · durable outbox"]')
    add('    safety["Policy + approvals<br/>redaction · audit"]')
    add('    control["Scheduler · state<br/>context · metrics"]')
    add("  end")
    add('  subgraph services["Core services · live manifests"]')
    add('    service_layer["<b>' + f'{len(services)} supervised services</b><br/>'
        + "<br/>".join(lines_of(service_names)) + '"]')
    add("  end")
    add('  subgraph providers["Tool providers · live manifests"]')
    add('    provider_layer["<b>' + f'{len(providers)} tool packs</b><br/>'
        + " · ".join(provider_names) + '"]')
    add("  end")
    add('  subgraph agents["Agent plane"]')
    add('    plane["AgentPlane<br/>directory · router · scheduler"]')
    add('    agent_layer["<b>' + f'{len(agents)} configured agents</b><br/>'
        + "<br/>".join(lines_of(agent_names, 2)) + '"]')
    add('    profiles["Markdown profiles<br/>'
        + f'{len(model["profiles"])} definitions"]')
    add('    proactive["Proactive schedules"]')
    add("  end")
    add('  subgraph runtime["Agent runtime"]')
    add('    rt["AgentRuntime<br/>context · history · cancellation"]')
    add('    llm["LLMManager<br/>Ollama · OpenAI · Anthropic"]')
    add('    tools["ToolService<br/>catalog · executor · MCP"]')
    add("  end")
    add('  subgraph data["State and storage"]')
    add('    db[("SQLite<br/>users · runs · events · memory")]')
    add('    files[("Workspaces<br/>sandboxed files")]')
    add('    checkpoints[("Checkpoints<br/>durable runs/workflows")]')
    add('    external["LLM providers<br/>local or hosted"]')
    add("  end")

    add("  browser --> api")
    add("  link --> api")
    add("  mcpclient --> api")
    add("  api --> pages")
    add("  api --> runs")
    add("  api --> sup")
    add("  runs --> bus")
    add("  sup --> bus")
    add("  bus --> safety")
    add("  bus --> control")
    add("  sup --> service_layer")
    add("  service_layer --> agent_layer")
    add("  sup --> plane")
    add("  plane --> agent_layer")
    add("  plane --> profiles")
    add("  proactive --> plane")
    add("  agent_layer --> rt")
    add("  rt --> llm")
    add("  rt --> tools")
    add("  rt --> service_layer")
    add("  tools --> provider_layer")
    add("  llm --> external")
    add("  service_layer --> db")
    add("  rt --> db")
    add("  rt --> files")
    add("  control --> checkpoints")

    add("  classDef client fill:#ecfeff,stroke:#0891b2,color:#164e63;")
    add("  classDef edge fill:#eef2ff,stroke:#4f46e5,color:#312e81;")
    add("  classDef kernel fill:#fef2f2,stroke:#dc2626,color:#7f1d1d;")
    add("  classDef service fill:#f0fdf4,stroke:#16a34a,color:#14532d;")
    add("  classDef provider fill:#fffbeb,stroke:#d97706,color:#78350f;")
    add("  classDef agent fill:#faf5ff,stroke:#9333ea,color:#581c87;")
    add("  classDef runtime fill:#f0f9ff,stroke:#0284c7,color:#0c4a6e;")
    add("  classDef data fill:#f8fafc,stroke:#475569,color:#0f172a;")
    add("  class browser,link,mcpclient client;")
    add("  class api,pages,runs edge;")
    add("  class sup,bus,safety,control kernel;")
    add("  class service_layer service;")
    add("  class provider_layer provider;")
    add("  class plane,agent_layer,profiles,proactive agent;")
    add("  class rt,llm,tools runtime;")
    add("  class db,files,checkpoints,external data;")
    return "\n".join(lines) + "\n"


def _components_mermaid(model: Dict[str, Any]) -> str:
    components = model["components"]
    services = [item for item in components if item["kind"] != "tool_provider"]
    providers = [item for item in components if item["kind"] == "tool_provider"]

    lines: List[str] = []
    add = lines.append
    add('%%{init: {"theme": "base", "themeVariables": {'
        '"fontFamily": "Inter, Segoe UI, sans-serif", '
        '"fontSize": "15px", "primaryColor": "#eef2ff", '
        '"primaryBorderColor": "#4f46e5", "primaryTextColor": "#111827", '
        '"lineColor": "#64748b", "clusterBkg": "#f8fafc", '
        '"clusterBorder": "#cbd5e1"}}}%%')
    add("flowchart LR")
    add('  subgraph services["Services"]')
    for item in services:
        nid = _node_id("svc", item["id"])
        caps = _short(item["provides"], 3)
        label = item["id"] + (f"<br/><small>{caps}</small>" if caps else "")
        add(f'    {nid}["{label}"]')
    add("  end")
    add('  subgraph providers["Tool providers"]')
    for item in providers:
        nid = _node_id("tool", item["id"])
        caps = _short(item["provides"], 3)
        add(f'    {nid}["{item["id"]}<br/><small>{caps}</small>"]')
    add("  end")

    providers_by_cap: Dict[str, str] = {}
    for item in components:
        prefix = "tool" if item["kind"] == "tool_provider" else "svc"
        for cap in item["provides"]:
            providers_by_cap.setdefault(cap, _node_id(prefix, item["id"]))
    for item in components:
        prefix = "tool" if item["kind"] == "tool_provider" else "svc"
        nid = _node_id(prefix, item["id"])
        for requirement in item["requires"]:
            target = providers_by_cap.get(requirement)
            if target and target != nid:
                add(f"  {nid} -.->|{requirement}| {target}")
    add("  classDef service fill:#f0fdf4,stroke:#16a34a,color:#14532d;")
    add("  classDef provider fill:#fffbeb,stroke:#d97706,color:#78350f;")
    add("  class " + ",".join(_node_id("svc", i["id"]) for i in services)
        + " service;")
    add("  class " + ",".join(_node_id("tool", i["id"]) for i in providers)
        + " provider;")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ markdown
def _table(model: Dict[str, Any]) -> str:
    rows = ["| Component | Kind | Provides | Requires |",
            "|---|---|---|---|"]
    for item in model["components"]:
        provides = "<br/>".join(f"`{cap}`" for cap in item["provides"]) or "—"
        requires = "<br/>".join(f"`{cap}`" for cap in item["requires"]) or "—"
        rows.append(f"| `{item['id']}` | {item['kind']} | {provides} | {requires} |")
    rows.append("")
    rows.append("| Agent | Class | ID |")
    rows.append("|---|---|---|")
    for item in model["agents"]:
        if not item.get("enabled", True):
            continue
        rows.append(
            f"| {item.get('name', '—')} | `{item.get('class', '—')}` | "
            f"`{item.get('agent_id', '—')}` |")
    return "\n".join(rows)


def _generated_block(model: Dict[str, Any], overview: str,
                    components: str) -> str:
    return "\n".join([
        START,
        "",
        "<!-- This block is written by scripts/framework_map.py. -->",
        "",
        "```mermaid",
        overview.rstrip(),
        "```",
        "",
        "### Component capabilities",
        "",
        "Each dotted edge is a declared requirement resolved through the kernel",
        "capability registry. Isolated nodes expose capabilities without requiring",
        "another component.",
        "",
        "```mermaid",
        components.rstrip(),
        "```",
        "",
        "### Live component manifest",
        "",
        _table(model),
        "",
        END,
    ])


def _document(generated: str) -> str:
    return f"""# Framework map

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
| Kernel control | Supervisor, event bus, policy, scheduler, state, metrics | `vira/kernel/` |
| Services | Tool, memory, knowledge, RAG, insights, workflow, jobs, agent runtime | `vira/*/component.py`, `vira/tooling/service.py` |
| Tool providers | `web`, `workspace`, `runtime`, `database`, `vira` tool packs | `vira/tooling/servers/` |
| Agent plane | Agent directory, router, scheduler and per-agent components | `vira/kernel/agents/` |
| Agent runtime | LLM calls, tool execution, memory, history, cancellation | `vira/agent_runtime/` |
| State | SQLite, workspaces, checkpoints, external LLM providers | `vira/auth/database.py`, `data/` |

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
    C->>L: native tool loop (or text fallback)
    L->>T: tool call
    T-->>L: structured result
    L-->>C: final answer
    C-->>D: agent.response
    D-->>A: run update
    U->>A: GET /api/v1/chat/runs/{{id}}
    A-->>U: status + response
```

## Agent stack

```mermaid
classDiagram
    class BaseAgent {{
        +TaskRequest request
        +TaskResult result
        +lifecycle hooks
        +toolbox / memory / knowledge
    }}
    class LLMAgent {{
        +prompt assembly
        +engine: auto|native|text
        +delegation / lessons
    }}
    class ConversationalAgent {{
        +history
        +agent.response events
    }}
    class ChatAgent {{
        +default agent
        +chat webpage
    }}
    class NativeLoop {{
        +native tool calls
        +parallel safe calls
        +compaction / budgets
    }}
    BaseAgent <|-- LLMAgent
    LLMAgent <|-- ConversationalAgent
    ConversationalAgent <|-- ChatAgent
    LLMAgent --> NativeLoop : engine=auto/native
```

## Tool call path

```mermaid
flowchart LR
    A["Agent selects a tool"] --> B["Toolbox<br/>allow/deny · pinned · MCP"]
    B --> C["ToolService<br/>catalog + executor"]
    C --> D{{"Policy decision"}}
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

{generated}
"""


# ------------------------------------------------------------------- outputs
def write(model: Dict[str, Any], *, render: bool) -> None:
    overview = _overview_mermaid(model)
    components = _components_mermaid(model)
    generated = _generated_block(model, overview, components)
    DOC.parent.mkdir(parents=True, exist_ok=True)

    if DOC.is_file():
        text = DOC.read_text(encoding="utf-8")
        if START in text and END in text:
            before = text.split(START, 1)[0]
            after = text.split(END, 1)[1]
            text = before + generated + after
        else:
            text = _document(generated)
    else:
        text = _document(generated)
    DOC.write_text(text, encoding="utf-8")

    if render:
        _render_svg(overview, SVG, "framework map")
        _render_svg(components, SVG_COMPONENTS, "component graph")


def _render_svg(mermaid: str, target: Path, label: str) -> bool:
    mmdc = shutil.which("mmdc")
    npx = shutil.which("npx")
    if not mmdc and not npx:
        print(f"framework map: mermaid-cli not found; {label} SVG not rendered",
              file=sys.stderr)
        return False

    with tempfile.TemporaryDirectory(prefix="vira-framework-map-") as tmp:
        tmp_path = Path(tmp)
        source = tmp_path / "diagram.mmd"
        rendered = tmp_path / "diagram.svg"
        puppeteer = tmp_path / "puppeteer.json"
        source.write_text(mermaid, encoding="utf-8")
        puppeteer.write_text(json.dumps({
            "args": ["--no-sandbox", "--disable-setuid-sandbox"],
        }), encoding="utf-8")

        command = ([mmdc] if mmdc else
                   [npx, "-y", "@mermaid-js/mermaid-cli"])
        command += [
            "-p", str(puppeteer),
            "-i", str(source),
            "-o", str(rendered),
            "-b", "white",
        ]
        try:
            result = subprocess.run(
                command, cwd=ROOT, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"framework map: {label} SVG render failed: {exc}",
                  file=sys.stderr)
            return False
        if result.returncode != 0 or not rendered.is_file():
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            print(f"framework map: {label} SVG render failed: "
                  + (detail[-1] if detail else "unknown error"), file=sys.stderr)
            return False
        target.write_text(rendered.read_text(encoding="utf-8"), encoding="utf-8")
    return True


def check(model: Dict[str, Any], *, render: bool) -> int:
    overview = _overview_mermaid(model)
    components = _components_mermaid(model)
    generated = _generated_block(model, overview, components)
    problems = []
    if not DOC.is_file():
        problems.append(f"missing {DOC.relative_to(ROOT)}")
    else:
        text = DOC.read_text(encoding="utf-8")
        if generated not in text:
            problems.append(f"{DOC.relative_to(ROOT)} is stale")
    if render:
        for path in (SVG, SVG_COMPONENTS):
            if not path.is_file():
                problems.append(f"missing {path.relative_to(ROOT)}")
    for problem in problems:
        print(f"framework map: {problem}", file=sys.stderr)
    return 1 if problems else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="exit non-zero when generated outputs are stale")
    parser.add_argument("--no-render", action="store_true",
                        help="write Mermaid/Markdown without invoking mermaid-cli")
    args = parser.parse_args(argv)

    model = collect()
    render = not args.no_render
    if args.check:
        return check(model, render=render)
    write(model, render=render)
    print(f"wrote {DOC.relative_to(ROOT)}")
    if render:
        for path in (SVG, SVG_COMPONENTS):
            if path.is_file():
                print(f"wrote {path.relative_to(ROOT)}")
    print(f"{len(model['components'])} components, "
          f"{len(model['agents'])} configured agents, "
          f"{len(model['routes'])} route groups")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
