# Troubleshooting

## Run the doctor

Before changing anything, run the first-run health check from the VIRA directory:

```bash
python -m vira_server doctor
```

Or, if you only want a machine-readable report:

```bash
python -m vira_server doctor --json
```

It checks Docker and Compose, Ollama reachability, the selected model and its
context size, port conflicts, TLS/cookie coherence, the Chatbot agent, database
writability and the master key. Every warning or failure prints a suggested fix.

The TLS check catches the most common local sign-in problem: `auth_cookie_secure`
is `true` while the dashboard is opened over plain `http://`, so the browser
refuses to store the `Secure` session cookie. Keep `auth_cookie_secure: false` for
local HTTP, or set it to `true` and open the HTTPS URL behind a trusted proxy.

If the Chatbot is slow or makes poor tool choices, read
[Choose a local model](models.md) before concluding the server is broken.

## Console logs are too noisy or too quiet

The default console format is compact and runs at `INFO`:

```text
20:00:29 | INFO    | host.py:286 | ✓ Core modules loaded
```

Useful switches:

```bash
VIRA_LOG_LEVEL=DEBUG python -m vira_server api      # tool routing and agent detail
VIRA_LOG_LEVEL=TRACE python -m vira_server api      # every event (very noisy)
VIRA_LOG_JSON=1 python -m vira_server api           # structured logs for a collector
VIRA_ACCESS_LOG=1 python -m vira_server api         # log every HTTP request
```

`VIRA_ACCESS_LOG` is off by default because the dashboard polls in the
background. Turn it on only while debugging a specific request.

## The dashboard says “Needs attention”

That is the live runtime banner, not the first-run setup result. Open the bullet
under the banner first. The most common causes are:

- **Core modules are not running.** Start VIRA from its install directory, or
  check `kernel.plugins_dir` in `config.yaml`. Starting the server from a
  different directory can make the relative module path disappear.
- **The agent orchestrator is not loaded.** The log should say
  `Agent orchestrator assigned`. If it does not, read the boot log for the
  module error.
- **The live event stream is disconnected.** Refresh the page; it reconnects
  automatically.
- **No admin account is configured.** Finish the setup page first.

Click **Run the setup check** in the banner. The card below runs a real tool call
and the database boundary check, and shows the fix for each red item.

## The setup card says “Needs attention”

The card is the first-run check. The red line tells you what failed:

| Check | What to do |
|---|---|
| Model | `ollama pull <model>` on the machine running Ollama |
| Ollama | Start Ollama and confirm the URL in `config.yaml` |
| Modules | Start VIRA from the install directory |
| Orchestration | Restart VIRA and check the boot log |
| Tool call | Check agent tool permissions |
| Read-only database | Check the database path and file permissions |

If you still need details:

## Docker is missing on Windows

Install Docker Desktop, enable WSL2 if prompted, reboot, start Docker Desktop,
then re-run the installer.

## Docker is missing on Linux

The one-command installer installs Docker Engine automatically. If it cannot,
install Docker from your distribution's repository, then re-run the installer.

## No GPU

VIRA falls back to CPU, which is slower. To use an NVIDIA GPU, see the GPU
section of [Docker and deployment](install/docker.md).

## Apple Silicon

Use native Ollama on macOS (`--host-ollama`). Docker Desktop runs a Linux VM and
cannot use Metal GPU acceleration.

## Model pull fails

The selected model may not be available under that name. Set
`VIRA_OLLAMA_MODEL` in `.env`, then pull the same name manually:

```bash
docker compose --env-file .env -f deploy/compose.yaml exec ollama ollama pull <model>
```

## Port is already in use

Re-run the installer with `--port 8080`, or change `VIRA_PORT` in `.env` and
restart.

## A device cannot reach the server

- Use the server's LAN address on the device, not `localhost`.
- Set `VIRA_BIND_ADDRESS=0.0.0.0` in `.env` and restart.
- Allow port `8000` through the host firewall.
- Keep `auth_cookie_secure: false` only for local HTTP; use HTTPS otherwise.

## Android Usage Access switch is greyed out

Android 13 and newer restrict some special access for apps installed outside the
Play Store. If the **Permit access to app usage data** switch is disabled and
shows **Controlled by restricted setting**:

1. Open **Settings → Apps → Manage apps → VIRA Companion**.
2. Tap the **⋮** menu in the top-right.
3. Choose **Allow restricted settings** and confirm.
4. Return to **Usage access → VIRA Companion** and turn the switch on.

Play Store installs do not hit this restriction. For USB/ADB development builds
you can grant it directly:

```bash
cd client
./tool/grant_android_permissions.sh
```

## Where are the logs?

```bash
docker compose --env-file .env -f deploy/compose.yaml logs -f vira-server
docker compose --env-file .env -f deploy/compose.yaml logs -f worker
```

Operational endpoints: `/api/v1/system/health` (public summary, admin detail with a session)
and `/api/v1/system/metrics` (administrator).

## Still stuck?

Open an issue at <https://github.com/Vishalsng112/VIRA/issues> with the output of
`docker compose --env-file .env -f deploy/compose.yaml ps`, `docker compose --env-file .env -f deploy/compose.yaml logs vira-server` and your OS/architecture.
