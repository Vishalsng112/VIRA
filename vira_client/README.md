# VIRA Client

Flutter application for a self-hosted VIRA server.

## Phase 0

This scaffold contains:

- a generated API surface under `lib/generated/api/` from
  `docs/reference/openapi-app-v1.json`;
- authentication with secure token storage;
- session restore through `GET /app/v1/auth/me`;
- bootstrap through `GET /app/v1/bootstrap`;
- a responsive shell with five modules;
- design tokens and light/dark themes;
- no-comments and import-boundary checks;
- widget and model tests.

Feature pages are placeholders for later phases.

## Run

```bash
flutter pub get
python3 ../scripts/mock_client_api.py
flutter run -d linux
```

The default API address is `http://127.0.0.1:8090`. Override it with:

```bash
flutter run --dart-define=VIRA_SERVER_URL=http://192.168.1.20:8000
```

The mock accepts any username and password.

## Checks

```bash
dart format --set-exit-if-changed lib test tool
flutter analyze
dart run tool/check_no_comments.dart
dart run tool/check_imports.dart
flutter test
```

## Regenerate

```bash
python3 ../scripts/export_app_openapi.py
python3 ../scripts/generate_client_api.py
dart format lib/generated
```

Do not edit files under `lib/generated/` by hand.

## Structure

```text
lib/
  app/              application widget, router, shell
  core/             config, design, network, result primitives
  features/         auth, chat, workspaces, knowledge, devices, settings
  generated/api/    generated models, paths and HTTP client
tool/               repository checks
test/               model, shell and auth tests
```
