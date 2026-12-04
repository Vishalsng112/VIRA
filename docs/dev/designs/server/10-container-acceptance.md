# Container Acceptance

Status: Step 5B complete
Image: `vira-server:step5b`
Platforms verified: `linux/amd64`, `linux/arm64`

## Build

```bash
docker build -f Dockerfile.vira-server -t vira-server:step5b .
docker buildx build --platform linux/amd64,linux/arm64 \
  -f Dockerfile.vira-server -t vira-server:multiar \
  --output type=oci,dest=vira-server-multiar.tar .
```

The multi-platform export completed successfully and produced an OCI archive.

## API smoke test

```bash
docker run -d --name vira-server-step5b -p 18000:8000 \
  -v /tmp/vira-server-data:/data vira-server:step5b
```

Results:

```text
GET /livez                   200 {"status":"ok"}
GET /api/v1/system/health    200 {"state":"healthy","database":true}
container user               1000
database file                12288 bytes
```

## CLI mode

```bash
docker exec vira-server-step5b python -m vira_server health
```

Result:

```json
{"components":{},"database":true,"detail":"","state":"healthy"}
```

## Worker mode

```bash
docker run -d --name vira-worker-step5b \
  -v /tmp/vira-worker-data:/data vira-server:step5b \
  python -m vira_server worker
```

Results:

```text
worker running               true
SIGTERM exit code            0
OOM killed                   false
```

## Graceful shutdown

```bash
docker stop -t 10 vira-server-step5b
```

Observed log sequence:

```text
Shutting down
Waiting for application shutdown.
Application shutdown complete.
Finished server process
```

The container exit code is `143`, the normal Docker result for SIGTERM.

## Volume persistence

1. Start the API with `/data` mounted.
2. Verify `/data/vira-server.sqlite3` exists.
3. Stop the container.
4. Start the same container again with the same volume.
5. Verify `/livez` and `/api/v1/system/health`.

The database file and health checks survived the restart.

## Architecture checks

| Platform | Result |
|---|---|
| `linux/amd64` | API, CLI and worker verified |
| `linux/arm64` | API verified through QEMU emulation |
| multi-platform OCI export | verified for amd64 and arm64 |

macOS and Windows were not executed on this host. They use the same OCI image
through their container runtime and require separate host smoke tests before a
release claim.

## Container contract

- non-root runtime user
- writable paths limited to mounted volumes
- healthcheck against `/livez`
- graceful SIGTERM shutdown
- no host path required at startup
- one image for API, CLI and worker modes

## Open release checks

- macOS Docker smoke test
- Windows Docker smoke test
- image signing and SBOM publication
- real external PostgreSQL smoke test

These are release-environment checks, not blockers for the new implementation
scaffold.
