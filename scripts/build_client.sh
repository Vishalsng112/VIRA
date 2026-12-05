#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLIENT="$ROOT/vira_client"
DIST="$ROOT/dist"

cd "$CLIENT"
dart format --set-exit-if-changed lib test tool
flutter analyze
dart run tool/check_no_comments.dart
dart run tool/check_imports.dart
flutter test

mkdir -p "$DIST"
rm -f "$DIST/vira-client-web.zip" "$DIST/vira-client-linux-x86_64.zip"

flutter build web --release --no-wasm-dry-run
(
  cd build/web
  zip -qr "$DIST/vira-client-web.zip" .
)

flutter build linux --release
(
  cd build/linux/x64/release
  zip -qr "$DIST/vira-client-linux-x86_64.zip" bundle
)

ls -lh "$DIST"/vira-client-*.zip
