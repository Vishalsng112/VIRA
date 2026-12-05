# Getting started

VIRA has two pieces:

- **VIRA Server** — the API, dashboard, chat, agents, tools, memory and scheduler.
  It runs as a Linux container through Docker, on Linux, macOS or Windows.
- **VIRA Client** — the optional device companion that collects usage, focus,
  battery and health signals. It connects to VIRA Server.

## One-command install (recommended)

Linux and macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/scripts/install.sh | bash
```

Windows PowerShell:

```powershell
irm https://raw.githubusercontent.com/Vishalsng112/VIRA/main/scripts/install.ps1 | iex
```

The installer detects your OS, architecture, memory, free disk and GPU, installs
or checks Docker, chooses a suitable Ollama model, downloads VIRA, starts the
server and worker, pulls the model and opens the dashboard. By default that is
<http://localhost:8000>; on a headless machine it prints the URL instead.

Create your account on first run. The dashboard then shows a **Check your
setup** card. Click **Test my setup**; it runs a real tool call and checks the
model, Chatbot, core modules, agent orchestration, database boundary and
encryption key without a terminal.

The separate **health banner** shows the live runtime. If it says “Needs
attention”, use the **Run the setup check** link there; see
[Troubleshooting](troubleshooting.md#the-dashboard-says-needs-attention).

If the card reports a problem and you want the full diagnostic:

```bash
python -m vira_server doctor
```

It verifies Python dependencies, writable directories, the database, the
configured LLM provider/model (including Ollama reachability and context size)
and sandbox runtime availability. If the model is too small for your hardware,
see [Choose a local model](models.md).

!!! info "Review before you run"
    The installers are plain shell and PowerShell scripts in
    [`scripts/`](https://github.com/Vishalsng112/VIRA/tree/main/scripts). Read
    them first if you prefer to know exactly what runs on your machine.

## Manual install with Docker

The release install uses a published image; it does not build from source.

```bash
mkdir -p ~/vira && cd ~/vira
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/deploy/compose.release.yaml -o compose.yaml
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/.env.example -o .env
```

Set the release image in `.env`:

```bash
VIRA_SERVER_IMAGE=ghcr.io/vishalsng112/vira-server:0.8.0-alpha.1
```

Start the server and pull the model:

```bash
docker compose --env-file .env -f compose.yaml pull
docker compose --env-file .env -f compose.yaml up -d
docker compose --env-file .env -f compose.yaml --profile setup run --rm model-pull
```

Open <http://localhost:8000>.

For GPU, native-Ollama and development variants, see
[Docker and deployment](install/docker.md).

## Connect a device

1. Install **VIRA Client** on the phone or desktop. See [VIRA Client](client.md).
2. Either sign in with the same VIRA account, or open **Devices** in the
   dashboard, choose **Generate pairing code**, and scan the QR on Android or
   paste the code and server address on Linux.
3. Approve the signals you want to share. VIRA Client captures nothing that you
   have not enabled.

The dashboard and chat work without VIRA Client.

To reach the server from another network without exposing it to the public
internet, see [Remote access](remote-access.md).

## Next steps

- [One-command install options](install/one-command.md)
- [Docker, Ollama and GPU](install/docker.md)
- [Troubleshooting](troubleshooting.md)
