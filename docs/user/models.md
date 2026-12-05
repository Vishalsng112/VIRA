# Choose a local model

VIRA ships with **`qwen3.5:9b`** through Ollama. That is the recommended
first-run model: it follows native tool calls reliably and fits an 8–16 GB
machine.

The Chatbot drives tools through native function calls. Very small models can
chat well and still fail that job by repeating calls, inventing tool names or
ignoring available tools. Use this page to pick a model that matches your
hardware before you conclude that VIRA is broken.

!!! warning "Tool use below the recommended tier"
    Tool use may be unreliable below about **4 GB RAM or a 4B-parameter model**.
    If the agent repeats calls or ignores tools, move up a tier or use a cloud
    fallback.

## Tiers by memory and GPU

| Tier | RAM | Suggested model | Tool reliability | Notes |
|---|---|---|---|---|
| Minimal | 4–8 GB | `llama3.2:3b` | Experimental | Chat works; multi-step tool use is unreliable. Use for quick tests. |
| Recommended | 8–16 GB | `qwen3.5:9b` | Good | VIRA's default. Strong tool support for its size. |
| Comfortable | 16–32 GB | `qwen2.5:14b` | Better | Better instruction following and tool selection. |
| Large | 32 GB+ | `qwen2.5:32b` | Best local | Best local quality; needs a GPU or a large-memory host to be usable. |

The one-command installer chooses a tier from detected RAM. Override it with:

```bash
VIRA_OLLAMA_MODEL=qwen2.5:14b scripts/install.sh
```

A GPU does not change the tier names, but it changes what is comfortable: a
24 GB GPU can run the 32B tier quantized while a CPU-only host with the same RAM
will be too slow for a good first impression.

## Context size matters more than parameter count

A model also needs room for the tool catalogue, history and observations. VIRA
passes Ollama's `num_ctx` explicitly because Ollama's own default can drop the
start of a long prompt.

Provider settings live under `server.llm_providers` in `config.yaml`:

```yaml
server:
  default_llm_provider: local
  llm_providers:
    local:
      type: ollama
      base_url: "http://localhost:11434"
      models:
        - "qwen3.5:9b"
      context_window: 32768   # console metadata and num_ctx fallback
      options:
        num_ctx: 32768
      think: false
```

`options` is passed straight to Ollama's request `options` object, so any
parameter Ollama supports works there:
```yaml
      options:
        num_ctx: 32768
        temperature: 0.2
        top_p: 0.9
        top_k: 40
        repeat_penalty: 1.05
        seed: 42
```

The console discovers installed models from Ollama's `/api/tags` endpoint every
time Settings loads, so a model pulled with `ollama pull` appears without
editing `config.yaml`. The `models` list in the provider config is only the
startup default and fallback.

`keep_alive` is a top-level Ollama request field, so it sits beside `options`,
not inside it:

```yaml
      keep_alive: 30m
```

`think` is also top-level. The default configuration sets `think: false` so
`qwen3.5:9b` does not spend output tokens on hidden reasoning. Omit the key to
use the model's own default. Tool selection is model-dependent, so if a model
answers worse with thinking off, test it with the key removed.

Provider values are final. An agent's model, step budget and token settings
cannot override `options`, `keep_alive` or `think`.

VIRA does not send `temperature` unless `options.temperature` is set, so
Ollama uses the model's own sampling default. Add it to `options` when you want
a fixed value:

```yaml
      options:
        temperature: 0.2
```

If you use a smaller model, keep `num_ctx` at **8192 or more**. If `options`
does not set `num_ctx`, `context_window` is used as the fallback.

Run the doctor to confirm the model is installed and the context is configured:

```bash
python -m vira_server doctor
```

## Check your machine first

```bash
python -m vira_server doctor
```

The doctor checks Python dependencies, writable data/workspace/storage
directories, database health, the configured LLM provider and model, Ollama
reachability and context size, and sandbox runtime availability. See
[Troubleshooting](troubleshooting.md#run-the-doctor) for the full list.

## Cloud fallback

A local model is optional. If your hardware cannot run the recommended tier, or
you want faster answers, configure a cloud provider.

OpenAI:

```yaml
llm:
  default_model: "gpt-4o-mini"
  models:
    - name: "gpt-4o-mini"
      provider: "openai"
      model: "gpt-4o-mini"
      api_key: "${OPENAI_API_KEY}"
```

```bash
export OPENAI_API_KEY="..."
```

Anthropic:

```yaml
llm:
  default_model: "claude-3-5-sonnet-latest"
  models:
    - name: "claude-3-5-sonnet-latest"
      provider: "anthropic"
      model: "claude-3-5-sonnet-latest"
      api_key: "${ANTHROPIC_API_KEY}"
```

```bash
export ANTHROPIC_API_KEY="..."
```

Reload the runtime from the dashboard after changing `config.yaml`, or restart
VIRA. Provider keys are read from the environment and are never returned from
the API.

A larger Ollama host also works:

```bash
VIRA_OLLAMA_URL=http://gpu-box.lan:11434 python -m vira_server api
```

`VIRA_OLLAMA_URL` also moves Ollama-backed embeddings and reranking to that
host unless `VIRA_EMBEDDING_BASE_URL` or `VIRA_RERANKER_BASE_URL` explicitly
override them.

## Switch models without restarting

Administrators can switch the active Ollama model from the chat recovery panel
after a failure. The same action is available over the API:

```bash
curl -s http://localhost:8000/api/v1/models \
  -H "Authorization: Bearer <session>"
```

```bash
curl -s -X POST http://localhost:8000/api/v1/models/select \
  -H "Authorization: Bearer <session>" \
  -H "Content-Type: application/json" \
  -d '{"model": "qwen2.5:14b"}'
```

VIRA saves the choice to `config.yaml` and updates the running provider. Pull the
model first with `ollama pull <model>`.

## Verify after you change

Send a test message in the console and confirm the selected model appears in the
chat header. The server test suite covers provider selection and streaming
without requiring a live model:

```bash
python3 -m pytest vira_server/tests/test_integrations.py -q
```
