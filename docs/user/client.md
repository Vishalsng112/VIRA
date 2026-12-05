# VIRA Client

VIRA Client is the Flutter application for a self-hosted VIRA server. It targets
Android, iOS/iPadOS, Linux, macOS, Windows and web from one codebase.

The client talks only to the frozen public API at `/app/v1`. It never calls the
server's internal `/api/v1` route plane. The contract and schema live in
[Public client API](../reference/client-api.md) and
[openapi-app-v1.json](../reference/openapi-app-v1.json).

## Current status

Phases 0 to 6 of the [client delivery plan](../dev/designs/client/07-delivery-and-testing.md)
are complete:

- generated Dart models and paths from the frozen OpenAPI document;
- server URL entry and `/livez` reachability check;
- secure token storage, login, restore and logout;
- bootstrap and capability-based module gating;
- revoked-session lock and local token clear;
- responsive navigation shell;
- design tokens and light/dark themes;
- conversation list, message pagination and Markdown rendering;
- streamed runs with reconnect, sequence deduplication and cancel;
- tool timeline, approvals, retry and persistent drafts;
- workspace files, environment lifecycle and command streaming;
- snapshot create, restore and delete;
- knowledge search, item management and document upload;
- device list, consent, insights, pairing and secure credential storage;
- notification inbox, preferences and validated deep links;
- account export, deletion, privacy and diagnostics controls;
- administrator surface gated by role and capability;
- offline banner, cache eviction and accessibility checks;
- security review and release build script;
- no-comments and import-boundary checks;
- deterministic integration tests.

Feature screens are placeholders until their phases start. The application
opens to the login screen when no session exists and to the shell after a
successful login.

## Run from source

```bash
cd vira_client
flutter pub get
flutter run -d chrome
flutter run -d linux
flutter run -d macos
flutter run
```

The default API address is `http://127.0.0.1:8090`, which matches the mock
server. To target a real server:

```bash
flutter run --dart-define=VIRA_SERVER_URL=http://192.168.1.20:8000
```

Use HTTPS when the server is reachable from outside the local network.

## Mock server

The mock implements the core `/app/v1` flows and the same SSE event shape:

```bash
python3 scripts/mock_client_api.py
```

It listens on `http://127.0.0.1:8090`. Sign in with any username and password;
the mock accepts the request and returns the fixed token `mock-token`.

## Checks

```bash
cd vira_client
dart format --set-exit-if-changed lib test tool
flutter analyze
dart run tool/check_no_comments.dart
dart run tool/check_imports.dart
flutter test
```

## Regenerate the client

When the server contract changes additively:

```bash
python3 scripts/export_app_openapi.py
python3 scripts/generate_client_api.py
cd vira_client && dart format lib/generated
```

Generated files under `vira_client/lib/generated/` are never edited by hand.

## Platforms

The Flutter project contains Android, iOS, Linux, macOS, Windows and web
runners. Release artifacts are produced by the
[client workflow](https://github.com/Vishalsng112/VIRA/actions/workflows/build-client.yml).

## Related documents

- [Client system design](../dev/designs/client/README.md)
- [Functional requirements](../dev/designs/client/01-functional-requirements.md)
- [Flutter code structure](../dev/designs/client/06-flutter-code-structure.md)
