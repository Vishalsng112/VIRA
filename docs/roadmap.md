# Product roadmap

The canonical product roadmap lives at the repository root:

**[ROADMAP.md](https://github.com/Vishalsng112/VIRA/blob/main/docs/project/ROADMAP.md)**

It defines the maturity phases, acceptance criteria, deferred research and
success metrics. The task-level work queue is the
[VIRA Server roadmap](dev/roadmap/vira_server.md); agents and contributors
should pick tasks from there. The [client roadmap](dev/roadmap/client.md) holds
VIRA Companion delivery detail.

## Current priority: finish the VIRA Server cutover

The server implementation is complete and the legacy package has been removed.
The remaining owner work is the compatibility release, platform validation and
rollout evidence:

1. publish the compatibility release and tag;
2. validate Linux amd64/arm64, macOS Docker and Windows Docker;
3. confirm migration, rollback and backup procedures on a real dataset.

See the [VIRA Server roadmap](dev/roadmap/vira_server.md) for the exact task
list. The [five-minute proof](user/demo.md) and
[security overview](user/security.md) remain the user-facing evidence.
