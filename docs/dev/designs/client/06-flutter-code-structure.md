# Flutter Code Structure

## 1. Repository layout

```text
vira_client/
  lib/
    main.dart
    bootstrap/
      bootstrap.dart
      dependencies.dart
      startup_sequence.dart
    app/
      app.dart
      app_scope.dart
      shell/
        app_shell.dart
        navigation_manifest.dart
        adaptive_scaffold.dart
    core/
      result/
      network/
      db/
      routing/
      design/
      localization/
      connectivity/
      logging/
      platform/
      utils/
    features/
      onboarding/
      auth/
      chat/
      runs/
      approvals/
      workspaces/
      environment/
      knowledge/
      devices/
      inbox/
      notifications/
      settings/
      account/
      admin/
    generated/
      api/
      l10n/
      routes/
  assets/
    branding/
    illustrations/
  test/
  integration_test/
  tool/
    check_no_comments.dart
    check_imports.dart
    generate.sh
```

`lib/generated/` is produced by code generation and is never edited. `tool/`
holds repository checks that run in CI.

## 2. Feature template

Every feature has the same shape:

```text
features/<feature>/
  <feature>.dart            public barrel
  data/
    <entity>_dao.dart
    <feature>_repository_impl.dart
    <entity>_mapper.dart
  domain/
    <entity>.dart
    <feature>_repository.dart
    <feature>_failure.dart
  application/
    <feature>_controller.dart
    <feature>_state.dart
    <use_case>.dart
  presentation/
    <feature>_page.dart
    widgets/
    <feature>_route.dart
```

Rules:

- `<feature>.dart` exports only routes, the provider entry point and public
  state types;
- `presentation` may import `application`, `domain` and `core`;
- `application` may import `domain` and `core`;
- `domain` may import `core/result` and pure Dart, nothing else;
- `data` may import `domain`, `core` and generated code;
- no file imports another feature's `data`, `domain` or `application` directly;
- a feature that needs another feature's data consumes its public provider or
  use case.

## 3. Layer contracts

| Layer | Allowed imports | Forbidden |
|---|---|---|
| `domain` | `core/result`, pure Dart | Flutter, HTTP, Drift, generated API |
| `application` | `domain`, `core` | widgets, HTTP, Drift |
| `data` | `domain`, `core`, `generated` | widgets, controllers |
| `presentation` | `application`, `domain`, `core`, design system | HTTP, Drift, other features' internals |

The import checker enforces these rules. A violation fails CI; it is not
deferred to review.

## 4. Naming conventions

| Element | Convention | Example |
|---|---|---|
| File | `snake_case.dart` | `chat_controller.dart` |
| Type | `UpperCamelCase` | `ConversationListController` |
| Method and variable | `lowerCamelCase` | `loadOlderMessages` |
| Constant | `lowerCamelCase` | `maxBufferedBytes` |
| Enum value | `lowerCamelCase` | `StreamState.reconnecting` |
| Provider | `<name>Provider` | `bootstrapProvider` |
| Notifier | `<Feature>Controller` | `TerminalController` |
| DTO | `<Entity>Dto` | `ConversationDto` |
| Domain entity | `<Entity>` | `Conversation` |
| Failure | `<Reason>Failure` | `RateLimited` |
| Route | `<Feature>Route` | `WorkspaceRoute` |

Names state intent. Abbreviations are allowed only when they are the domain's
own vocabulary, such as `api`, `id`, `url` and `sse`.

## 5. No-comments rule

Dart source contains no `//`, `///`, `/* */` or `TODO`. Intent is expressed by:

- precise type names and signatures;
- small functions with one responsibility;
- tests that document behavior;
- architecture decision records in `docs/`;
- generated API documentation from OpenAPI, not copied into Dart.

Allowed exceptions, checked by `tool/check_no_comments.dart`:

| Exception | Reason |
|---|---|
| `// ignore:` and `// ignore_for_file:` | analyzer directives |
| shebang lines in tool scripts | not Dart source |
| generated files under `lib/generated/` | owned by the generator |
| `///` in generated files | owned by the generator |

The checker runs in CI and in the pre-commit hook. It fails on any other
comment token in `lib/` and `test/`.

## 6. Code generation

```text
tool/generate.sh
  openapi_generator     lib/generated/api
  riverpod_generator    providers
  freezed               immutable models where used
  drift_dev             database code
  go_router_builder      typed routes
  gen_l10n              lib/generated/l10n
```

Rules:

- generation runs from the frozen `docs/reference/openapi-app-v1.json`;
- generated output is committed so builds are reproducible;
- a contract change regenerates and fails tests until mappings are updated;
- no generated file is edited by hand;
- generation is reproducible: the same spec produces the same output.

## 7. Routing structure

```text
core/routing/
  routes.dart            sealed route types
  router.dart            GoRouter configuration
  guards.dart            auth, role and capability guards
  deep_link_parser.dart  validated external link parsing
```

```dart
sealed class AppRoute {
  const AppRoute();
}

final class ChatRoute extends AppRoute {
  const ChatRoute({this.conversationId});
  final String? conversationId;
}

final class WorkspaceRoute extends AppRoute {
  const WorkspaceRoute(this.workspaceId);
  final String workspaceId;
}
```

Routes are constructed from typed objects and serialized by `go_router_builder`.
A deep link is parsed into an `AppRoute`, checked by the guards, then navigated.
Unknown or unauthorized deep links open a safe fallback, never a blank screen.

## 8. Dependency injection

Dependencies are provided through Riverpod overrides, not service locators.

```dart
final apiClientProvider = Provider<ApiClient>((ref) {
  final config = ref.watch(apiConfigProvider);
  final tokens = ref.watch(tokenProvider);
  final endpoints = ref.watch(endpointSelectorProvider);
  final retry = ref.watch(retryPolicyProvider);
  final diagnostics = ref.watch(diagnosticsProvider);
  return ApiClient(
    config: config,
    tokens: tokens,
    endpoints: endpoints,
    retry: retry,
    diagnostics: diagnostics,
  );
});
```

`bootstrap/dependencies.dart` overrides only platform-specific adapters in
tests and integration runs. Features never construct infrastructure directly.

## 9. Design system usage

```text
core/design/
  tokens/
    colors.dart
    spacing.dart
    typography.dart
    radii.dart
  components/
    app_button.dart
    app_text_field.dart
    app_card.dart
    app_sheet.dart
    app_empty_state.dart
    app_error_state.dart
    app_skeleton.dart
  layout/
    breakpoints.dart
    adaptive_layout.dart
```

Rules:

- shared surfaces use design-system components;
- spacing and color literals are forbidden outside `tokens`;
- each component supports light, dark, high-contrast and 200 percent text;
- each feature page composes components rather than reimplementing them.

## 10. Localization

```text
core/localization/
  strings.dart          generated accessor
  locale_controller.dart
assets/l10n/
  app_en.arb
  app_hi.arb
  app_or.arb
```

English ships first. No user-facing string is hard-coded in a widget. Dates,
numbers and time zones use locale-aware formatters.

## 11. Error and state rendering contract

Every page declares one of four states:

```text
loading -> skeleton matching final layout
empty   -> explanation and primary action
error   -> localized message, correlation id, retry
content -> the feature itself
```

A page may add `stale` as a content modifier when cached data is shown after a
failed refresh. It may not add a fifth top-level state without a design update.

## 12. Platform adapters

Platform-specific behavior sits behind interfaces in `core/platform/`:

```text
SecureStorageAdapter
FileOpenerAdapter
ShareAdapter
BiometricAdapter
NotificationAdapter
BackgroundTaskAdapter
UsageAccessAdapter
```

Each has an unconditional interface and conditional implementations selected by
platform. Web implementations degrade explicitly: unsupported actions are
hidden or disabled with an explanation, never silently no-op.

## 13. Lint and analysis

`analysis_options.yaml` enables:

```text
flutter_lints
avoid_print
prefer_single_quotes
always_declare_return_types
unawaited_futures
avoid_dynamic_calls
use_super_parameters
```

Analysis treats warnings as errors in CI. `dart format` is enforced. The
no-comments and import checkers run after analysis.

## 14. Testing layout

```text
test/
  core/            result, retry, sse parser, redactor
  features/
    chat/
      chat_reducer_test.dart
      chat_repository_test.dart
      chat_page_test.dart
  fixtures/
    sse/
    api/
  helpers/
    fakes.dart
    test_app.dart
integration_test/
  auth_flow_test.dart
  chat_stream_test.dart
  workspace_command_test.dart
```

Fixture data mirrors the frozen API contract. Tests never call a live model, a
real server or the public network.

## 15. Build and flavors

| Flavor | Purpose | API default |
|---|---|---|
| `dev` | local development and mock server | configurable |
| `staging` | pre-release against a test server | configurable |
| `prod` | released build | user-configured server |

Builds are unsigned locally and signed by CI for release. The server URL is
entered by the user, not compiled in. Flavors change diagnostics defaults,
logging, and mock injection only; they never change business behavior.

## 16. Repository checks

```text
tool/check_no_comments.dart
tool/check_imports.dart
scripts/client.sh
  dart format --set-exit-if-changed
  flutter analyze
  dart run tool/check_no_comments.dart
  dart run tool/check_imports.dart
  flutter test
```

These commands are the client definition of done and match the server's
acceptance discipline.
