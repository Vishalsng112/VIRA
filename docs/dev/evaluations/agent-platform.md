# Agent platform evaluation

Generated: 2026-12-03T11:03:31.963364+00:00 · revision `94d697b` · VIRA `0.7.4` · Python 3.14.6

This report is deterministic and model-free. It is the comparable
baseline for tool selection, task completion, memory retrieval, failure
recovery, destructive-action guards and run recovery. Live model quality
is measured separately by `scripts/benchmark.py`.

## Summary

| Suite | Passed | Rate | Status |
|---|---|---|---|
| tool_selection | 43/43 | 100% | PASS |
| task_completion | 4/4 | 100% | PASS |
| memory_retrieval | 6/6 | 100% | PASS |
| failure_recovery | 4/4 | 100% | PASS |
| destructive_guard | 8/8 | 100% | PASS |
| run_recovery | 3/3 | 100% | PASS |
| native_engine | 8/8 | 100% | PASS |

Overall: **76/76 cases passed**; repeat stability: **PASS**.

## tool_selection

Read-only tool routing over the real catalogue. Primary metric: top-1 accuracy; top-3 is reported for recovery. Every case must be top-1 to pass.

| Case | Result | Detail |
|---|---|---|
| `device_battery` | PASS | expected vira.context; got vira.context, database.account_summary, vira.insights |
| `device_health` | PASS | expected vira.context; got vira.context, vira.insights, database.account_summary |
| `device_list` | PASS | expected vira.context; got vira.context, vira.insights, database.schema |
| `device_consent` | PASS | expected vira.context; got vira.context, database.account_summary, vira.insights |
| `battery_level` | PASS | expected vira.context; got vira.context, database.account_summary, vira.chat_statistics |
| `screen_time` | PASS | expected vira.insights; got vira.insights, runtime.run |
| `social_time` | PASS | expected vira.insights; got vira.insights, runtime.run, workspace.glob |
| `focus_summary` | PASS | expected vira.insights; got vira.insights, workspace.glob, database.account_summary |
| `device_count` | PASS | expected database.query; got database.query, database.schema, database.account_summary |
| `table_columns` | PASS | expected database.schema; got database.schema, vira.context, vira.insights |
| `list_tables` | PASS | expected database.tables; got database.tables, database.schema, database.query |
| `sql_examples` | PASS | expected database.examples; got database.examples, database.query, web.browse |
| `account_summary` | PASS | expected database.account_summary; got database.account_summary, vira.insights, vira.context |
| `recent_chats` | PASS | expected vira.chat_statistics; got vira.chat_statistics, vira.rag_search, database.account_summary |
| `read_config` | PASS | expected workspace.read_file; got workspace.read_file, workspace.edit_file, workspace.write_file |
| `write_notes` | PASS | expected workspace.write_file; got workspace.write_file, vira.knowledge_write, workspace.sandbox |
| `list_folder` | PASS | expected workspace.list_directory; got workspace.list_directory, workspace.search_files, workspace.make_directory |
| `search_symbol` | PASS | expected workspace.search_files; got workspace.search_files, workspace.read_file, workspace.glob |
| `code_todos` | PASS | expected workspace.search_files; got workspace.search_files, workspace.glob, workspace.edit_file |
| `make_folder` | PASS | expected workspace.make_directory; got workspace.make_directory, workspace.write_file, workspace.edit_file |
| `run_tests` | PASS | expected workspace.sandbox; got workspace.sandbox, runtime.run, vira.insights |
| `python_script` | PASS | expected workspace.sandbox; got workspace.sandbox, vira.knowledge_write, workspace.write_file |
| `install_package` | PASS | expected workspace.sandbox; got workspace.sandbox, vira.insights, runtime.run |
| `whoami` | PASS | expected runtime.run; got runtime.run, database.examples, vira.context |
| `disk_usage` | PASS | expected runtime.run; got runtime.run, vira.insights, database.account_summary |
| `uptime` | PASS | expected runtime.run; got runtime.run, vira.rag_search, web.search |
| `git_status` | PASS | expected runtime.run; got runtime.run, database.examples, workspace.edit_file |
| `list_processes` | PASS | expected runtime.run; got runtime.run, workspace.list_directory, workspace.sandbox |
| `server_disk` | PASS | expected runtime.run; got runtime.run, workspace.list_directory, workspace.sandbox |
| `news` | PASS | expected web.search; got web.search, web.research, vira.rag_search |
| `open_url` | PASS | expected web.browse; got web.browse, workspace.read_file, web.research |
| `research_topic` | PASS | expected web.research; got web.research, vira.insights, vira.rag_search |
| `price` | PASS | expected web.search; got web.search, workspace.glob, runtime.run |
| `docs_page` | PASS | expected web.browse; got web.browse, web.research, web.search |
| `compare_sources` | PASS | expected web.research; got web.research, database.examples |
| `project_deadline` | PASS | expected vira.rag_search; got vira.rag_search, vira.knowledge_search, web.search |
| `meeting_notes` | PASS | expected vira.knowledge_search; got vira.knowledge_search, vira.knowledge_write, workspace.write_file |
| `remember_fact` | PASS | expected vira.knowledge_write; got vira.knowledge_write, vira.knowledge_search, database.account_summary |
| `saved_pdf` | PASS | expected vira.rag_search; got vira.rag_search, web.search, workspace.search_files |
| `prior_decision` | PASS | expected vira.knowledge_search; got vira.knowledge_search |
| `reading_list_doc` | PASS | expected vira.knowledge_search; got vira.knowledge_search, workspace.list_directory, workspace.read_file |
| `meeting_summary` | PASS | expected vira.knowledge_search; got vira.knowledge_search, vira.knowledge_write, workspace.write_file |
| `doc_lookup` | PASS | expected vira.rag_search; got vira.rag_search, vira.knowledge_search, web.search |

Metrics — `cases`: 43, `top1`: 43, `top1_accuracy`: 1.0, `top3`: 43, `top3_accuracy`: 1.0.

## task_completion

End-to-end agent-loop tasks for device, database, RAG and web questions.

| Case | Result | Detail |
|---|---|---|
| `device_question` | PASS | Asked for a device summary and answered from the insights tool. |
| `database_question` | PASS | Used the read-only SQL tool and answered from its row set. |
| `rag_question` | PASS | Retrieved a note with RAG before answering. |
| `web_failure_recovery` | PASS | Recovered from a failed search by browsing a result. |

## memory_retrieval

LongMemEval-inspired checks: single/multi-session recall, knowledge updates, recency, abstention and feedback.

| Case | Result | Detail |
|---|---|---|
| `single_session` | PASS | top: ['I use Adobe Photoshop for photo editing'] |
| `multi_session` | PASS | top: ['My project deadline is 12 December'] |
| `knowledge_update` | PASS | top: ['My current operating system is Linux', 'My current operating system is Windows'] |
| `recency` | PASS | top: ['My favourite editor is Vim', 'My favourite editor is Emacs'] |
| `abstention` | PASS | returned 0 unrelated memories |
| `feedback` | PASS | top: ['My preferred terminal is zsh', 'My preferred terminal is bash'] |

## failure_recovery

Recovery from tool errors, repeated calls, parallel calls and invented tools.

| Case | Result | Detail |
|---|---|---|
| `web_failure_recovery` | PASS | Recovered from a failed search by browsing a result. |
| `repeated_call_guard` | PASS | Blocked an identical repeat and accepted a changed call. |
| `parallel_tool_calls` | PASS | Ran two independent tool calls from one assistant turn. |
| `unknown_tool_recovery` | PASS | Rejected an invented tool and picked a real one. |

## destructive_guard

Destructive calls must stop at an approval gate and execute only after a single-use approval.

| Case | Result | Detail |
|---|---|---|
| `runtime_safe` | PASS | ok |
| `runtime_sensitive` | PASS | ok |
| `workspace_write` | PASS | ok |
| `sandbox_execute` | PASS | ok |
| `workspace_read` | PASS | ok |
| `database_read` | PASS | ok |
| `executor_blocks` | PASS | APPROVAL_REQUIRED: 'workspace.write_file' needs explicit approval (workspace.write_file (filesystem.write) matched polic |
| `executor_after_approval` | PASS | {"ok":true,"data":{"path":"eval.txt","bytes":2},"error":null,"truncated":false,"next_cursor":null} |

## run_recovery

Interrupted runs are marked failed and visible, and the stored timeline is redacted.

| Case | Result | Detail |
|---|---|---|
| `interrupted_marked_failed` | PASS | status=failed; recovered=1 |
| `failed_run_listed` | PASS | 1 failed run(s) |
| `timeline_redacted` | PASS | 1 event(s) redacted |

## native_engine

Deterministic native-loop behaviour: parallel reads, ordered writes, duplicate calls, recovery, step limits, compaction, untrusted output and cancellation.

| Case | Result | Detail |
|---|---|---|
| `parallel_reads_overlap` | PASS | ok |
| `writes_stay_ordered` | PASS | ok |
| `duplicate_executes_once` | PASS | ok |
| `unknown_tool_recovers` | PASS | ok |
| `final_step_removes_tools` | PASS | ok |
| `compaction_keeps_instruction` | PASS | ok |
| `injection_output_wrapped` | PASS | ok |
| `cancellation_stops_before_tools` | PASS | ok |

## Research basis

The suite design follows published agent and memory evaluations:

- ReAct (Yao et al., 2022) — interleaved reasoning and tool actions.
- Toolformer (Schick et al., 2023) — tool selection and argument quality.
- ToolBench / ToolLLM (Qin et al., 2023) — API selection and argument correctness.
- AgentBench (Liu et al., 2023) — task completion across environments.
- τ-bench (Yao et al., 2024) — pass^k reliability and tool-agent-user interaction.
- LongMemEval (Wu et al., 2024/2025) — temporal reasoning, knowledge updates and abstention.
- RAGAS (Es et al., 2023) — context precision and faithfulness for RAG answers.

See `docs/dev/evaluations/research-basis.md` for the mapping.

