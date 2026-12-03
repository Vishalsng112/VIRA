# Tool-use benchmark

Generated: 2026-12-03 · revision `94d697b`

This benchmark has two layers. The deterministic layer runs without a
model and checks the agent loop's tool selection and recovery behaviour.
The live layer measures a real model and is intentionally run on the
machine that will serve users.

## Deterministic baseline (offline)

| Scenario | Category | Result | Tool calls | Steps | What it checks |
|---|---|---|---|---|---|
| `device_question` | device | PASS | vira.insights | 1 | Asked for a device summary and answered from the insights tool. |
| `database_question` | database | PASS | database.query | 1 | Used the read-only SQL tool and answered from its row set. |
| `rag_question` | rag | PASS | knowledge.search | 1 | Retrieved a note with knowledge search before answering. |
| `web_failure_recovery` | web | PASS | web.search, web.browse | 2 | Recovered from a failed search by browsing a result. |
| `repeated_call_guard` | robustness | PASS | vira.insights, vira.insights | 3 | Blocked an identical repeat and accepted a changed call. |
| `parallel_tool_calls` | robustness | PASS | vira.insights, vira.insights | 2 | Ran two independent tool calls from one assistant turn. |
| `unknown_tool_recovery` | robustness | PASS | vira.insights | 2 | Rejected an invented tool and picked a real one. |

Offline result: **7/7 scenarios passed**.

## Live run

Not recorded in this file. Run it against your server and model:

```bash
VIRA_USERNAME=you VIRA_PASSWORD=... python3 scripts/benchmark.py --runs 10 \
  --write docs/dev/benchmarks/tool-use-live.md
```

The Phase 2 target is at least 9/10 successful runs on the recommended
local model, with device, database and RAG questions answered from tools.

## Reproduce

```bash
python3 scripts/benchmark.py --offline
python3 -m unittest vira.tests.agent.test_benchmark -v
```
