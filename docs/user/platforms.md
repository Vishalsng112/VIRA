# Platform support

VIRA Client is one Flutter codebase with native runners for Android, iOS/iPadOS,
Linux, macOS, Windows and web. The server contract is the same on every platform.

## Support matrix

| Platform | Minimum | Status |
|---|---|---|
| Android | 10 | project runner present |
| iOS/iPadOS | 16 | project runner present |
| Linux | Flutter-supported desktop | project runner present |
| macOS | Flutter-supported desktop | project runner present |
| Windows | Flutter-supported desktop | project runner present |
| Web | current Chromium, Firefox, Safari | project runner present |

Phase 0 provides the application shell and authentication. Feature availability
by platform follows the delivery phases in
[Delivery and testing](../dev/designs/client/07-delivery-and-testing.md).

## Platform differences

| Capability | Android | iOS | Desktop | Web |
|---|---|---|---|---|
| Secure token storage | platform keystore | keychain | platform store | session storage |
| Deep links | app links | universal links | URL handler | browser routes |
| Background work | later phase | later phase | later phase | limited |
| Device sensors | later phase | later phase | later phase | not available |

Unsupported actions are hidden or disabled with an explanation, never silently
ignored.

## Building

```bash
cd vira_client
flutter build apk
flutter build ios
flutter build linux
flutter build macos
flutter build windows
flutter build web
```

Release builds are signed by the release workflow. The server address is entered
by the user or supplied with `--dart-define=VIRA_SERVER_URL=...`; it is not
compiled in.

## Diagnostics

Diagnostics are opt-in. The client records request method, path, status, duration
and correlation id, and never records tokens, passwords, file contents or tool
arguments. Exports are redacted and leave the device only when the user shares
them.

Platform storage:

| Platform | Location |
|---|---|
| Android | app-private storage |
| iOS | app container |
| Linux | XDG application data directory |
| macOS | app container |
| Windows | `%APPDATA%\com.vira.vira_client` |
| Web | site-scoped storage, cleared with site data |

## Uninstall and local data

| Platform | Steps |
|---|---|
| Android | Uninstall the app; revoke the device in VIRA if it was paired |
| iOS | Delete the app; revoke the device in VIRA if it was paired |
| Linux | Delete the bundle; remove the application data directory |
| macOS | Move VIRA Client to the Trash; clear the app container if prompted |
| Windows | Delete the installed folder; clear `%APPDATA%\com.vira.vira_client` |
| Web | Clear site data for the server origin |

Signing out clears the session token. Cached server data is scoped per server
and user and is cleared on sign-out.
