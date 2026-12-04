# Naming and Code Rules

Status: proposed

## Naming scheme

| Element | Rule | Example |
|---|---|---|
| Top-level package | bounded context, established noun | `agent`, `tools`, `identity` |
| Subpackage | collection or role | `routes`, `packs`, `adapters`, `ports` |
| Module | role suffix or domain noun | `service.py`, `store.py`, `contracts.py`, `policy.py` |
| Component | lifecycle-managed unit | `component.py` |
| Public contract | module boundary | `contracts.py` |
| Port | protocol for an external dependency | `ports.py` |
| Adapter | concrete external implementation | `adapters/fcm.py`, `adapters/s3.py` |
| Route module | one API resource group | `routes/devices.py` |
| Test module | mirrors the owning area | `tests/devices/test_access.py` |

Rules:

- lowercase file and package names only;
- no spaces, camel case or mixed case in paths;
- snake case for functions and variables;
- PascalCase for classes and Pydantic models;
- one concept per name;
- no abbreviations that are not already part of the domain vocabulary.

## Prohibited names

Never introduce:

```text
base.py
common.py
utils.py
helpers.py
misc.py
miscellaneous.py
shared.py
manager.py when a role-specific name exists
```

If a file needs one of these names, it is probably:

- a missing domain concept;
- a merge candidate;
- a contract that belongs in `contracts.py`;
- an adapter that belongs in `adapters/`.

## Preferred role suffixes

| Suffix | Meaning |
|---|---|
| `contracts.py` | public typed boundary |
| `models.py` | internal domain models |
| `service.py` | application use cases |
| `store.py` | persistence owned by the module |
| `policy.py` | decision rules |
| `component.py` | lifecycle and capability registration |
| `routes.py` | HTTP boundary |
| `ports.py` | protocols for injected dependencies |
| `adapter.py` | one external implementation |
| `registry.py` | lookup and versioning |
| `executor.py` | controlled execution |
| `worker.py` | background process |

## Qualified tool names

- tool names use `namespace.verb`;
- namespaces are stable and documented;
- verbs describe the action, not the implementation;
- package moves never rename a tool.

Examples:

```text
web.search
workspace.read_file
shell.run
sandbox.create
knowledge.search
database.query
vira.context
```

## Import rules

Allowed:

```python
from vira_server.knowledge.contracts import SearchRequest
from vira_server.knowledge.service import KnowledgeService
```

Not allowed:

```python
from vira_server.knowledge.store import KnowledgeStore
from vira_server.devices.core.store import DeviceStore
```

Rules:

- import public contracts, not private stores;
- no cross-module private imports;
- no circular imports at module import time;
- function-local imports are explicit lazy boundaries, not a way to hide a
  design cycle;
- `api` and `cli` are the only composition layers allowed to import all modules.

## Module ownership

A module owns:

- its tables and migrations;
- its models and policies;
- its public contract;
- its lifecycle component.

Other modules may:

- call the public service;
- consume the public event contract;
- resolve a declared capability.

Other modules may not:

- read or write its tables;
- import its private modules;
- depend on its adapter implementation;
- use its internal exceptions directly.

## Comments

- No inline comments in application code.
- No block comments explaining implementation.
- Public docstrings are allowed because they describe the public contract.
- Generated and vendored files are excluded.
- A comment is not a substitute for a clear name.
- If a block needs explanation, rename the symbol, extract a function or simplify
  the data flow.

## Code shape

- functions should do one thing;
- public functions have typed inputs and outputs;
- services are dependency-injected, not globally constructed at import time;
- modules do not perform I/O at import time;
- side effects happen in `start`, `execute`, `write` or an explicit command;
- configuration is passed in, not read deep inside a call path.

## Definition of a good module

A module is well shaped when:

- its public contract fits in one file;
- its store is replaceable through a port;
- its tests do not need another module's private helpers;
- a new feature changes the owner module and its callers, not unrelated modules;
- its name explains its responsibility without the parent package.
