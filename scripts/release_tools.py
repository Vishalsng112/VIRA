#!/usr/bin/env python3
"""Validate and package a unified VIRA release.

Usage:
    python3 scripts/release_tools.py check v0.8.0-alpha.1
    python3 scripts/release_tools.py notes v0.8.0-alpha.1 --dist dist
    python3 scripts/release_tools.py assets v0.8.0-alpha.1 --dist dist --write-checksums
    python3 scripts/release_tools.py manifest v0.8.0-alpha.1 --dist dist
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "VERSION"
CHANGELOG = ROOT / "docs" / "project" / "CHANGELOG.md"
CLIENT_PUBSPEC = ROOT / "vira_companion" / "pubspec.yaml"
FRONTEND_PACKAGE = ROOT / "vira_server" / "web" / "frontend" / "package.json"

TAG = re.compile(r"^v(?P<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$")
PUBSPEC_VERSION = re.compile(
    r"^version:\s*([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)", re.MULTILINE
)


@dataclass(frozen=True)
class Release:
    tag: str
    version: str

    @property
    def prerelease(self) -> bool:
        return "-" in self.version

    @property
    def title(self) -> str:
        return f"VIRA {self.version}"

    @property
    def checksums(self) -> str:
        return f"vira-{self.version}-checksums.txt"


def parse_tag(tag: str) -> Release:
    match = TAG.match(tag.strip())
    if not match:
        raise ValueError(f"invalid release tag {tag!r}; expected vX.Y.Z or vX.Y.Z-alpha.N")
    return Release(tag.strip(), match.group("version"))


def _project_version() -> str:
    return VERSION_FILE.read_text(encoding="utf-8").strip()


def _server_version() -> str:
    sys.path.insert(0, str(ROOT))
    try:
        from vira_server import __version__
        return __version__
    finally:
        try:
            sys.path.remove(str(ROOT))
        except ValueError:
            pass


def _client_version() -> str:
    match = PUBSPEC_VERSION.search(CLIENT_PUBSPEC.read_text(encoding="utf-8"))
    return match.group(1) if match else ""


def _frontend_version() -> str:
    value = json.loads(FRONTEND_PACKAGE.read_text(encoding="utf-8"))
    return str(value.get("version", ""))


def _changelog_section(version: str) -> str:
    text = CHANGELOG.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    return match.group(1).strip() if match else ""


def check(tag: str, github_output: Optional[str] = None) -> int:
    release = parse_tag(tag)
    failures: List[str] = []
    expected = _project_version()
    components = {
        "vira_server.__version__": _server_version(),
        "vira_companion/pubspec.yaml": _client_version(),
        "vira_server/web/frontend/package.json": _frontend_version(),
    }
    if release.version != expected:
        failures.append(
            f"tag version {release.version!r} does not match VERSION {expected!r}")
    for name, value in components.items():
        if value != expected:
            failures.append(f"{name} {value!r} does not match VERSION {expected!r}")
    if not _changelog_section(release.version):
        failures.append(
            f"CHANGELOG.md has no '## [{release.version}]' section")
    if "Unreleased" not in CHANGELOG.read_text(encoding="utf-8"):
        failures.append("CHANGELOG.md is missing an Unreleased section")

    if failures:
        for failure in failures:
            print(f"release check: {failure}", file=sys.stderr)
        return 1

    if github_output:
        with open(github_output, "a", encoding="utf-8") as handle:
            handle.write(f"tag={release.tag}\n")
            handle.write(f"version={release.version}\n")
            handle.write(f"title={release.title}\n")
            handle.write(f"prerelease={'true' if release.prerelease else 'false'}\n")

    print(f"release check: {release.title} is ready")
    return 0


def _bullets(section: str, limit: int = 6) -> List[str]:
    result: List[str] = []
    current: Optional[str] = None
    for line in section.splitlines():
        if line.startswith("- "):
            if current:
                result.append(" ".join(current.split()))
                if len(result) >= limit:
                    return result
            current = line[2:].strip()
        elif current and line.startswith(("  ", "\t")) and line.strip():
            current += " " + line.strip()
        elif current:
            result.append(" ".join(current.split()))
            current = None
            if len(result) >= limit:
                return result
    if current and len(result) < limit:
        result.append(" ".join(current.split()))
    return result


def _expected_assets(release: Release) -> List[str]:
    version = release.version
    return [
        f"vira-{version}-source.tar.gz",
        f"vira-companion-{version}-android.apk",
        f"vira-companion-{version}-ios-unsigned.zip",
        f"vira-companion-{version}-web.zip",
        f"vira-companion-{version}-linux-x86_64.AppImage",
        f"vira-companion-{version}-windows-x64.zip",
        f"vira-companion-{version}-macos-arm64.zip",
        release.checksums,
    ]


def _asset_label(name: str) -> str:
    if name.endswith("-android.apk"):
        return "Android APK"
    if name.endswith("-ios-unsigned.zip"):
        return "iOS (unsigned zip)"
    if name.endswith("-web.zip"):
        return "Web / PWA"
    if name.endswith("-linux-x86_64.AppImage"):
        return "Linux x86_64 AppImage"
    if name.endswith("-windows-x64.zip"):
        return "Windows x64"
    if name.endswith("-macos-arm64.zip"):
        return "macOS arm64"
    if name.endswith("-source.tar.gz"):
        return "Source archive"
    if name.endswith("-checksums.txt"):
        return "SHA-256 checksums"
    return name


def _existing_assets(release: Release, dist: Optional[str]) -> List[str]:
    expected = _expected_assets(release)
    if not dist:
        return expected
    root = Path(dist)
    if not root.exists():
        return []
    return [name for name in expected if (root / name).is_file()]


def _downloads_table(assets: Sequence[str]) -> List[str]:
    lines = ["| Artifact | File |", "|---|---|"]
    for name in assets:
        lines.append(f"| {_asset_label(name)} | `{name}` |")
    return lines


def notes(tag: str, dist: Optional[str] = None) -> int:
    release = parse_tag(tag)
    section = _changelog_section(release.version)
    highlights = _bullets(section)
    if not highlights:
        highlights = ["See the changelog for the complete list of changes."]
    assets = _existing_assets(release, dist)

    lines = [f"## {release.title}", ""]
    lines += [
        "Self-hosted server and device companion for AI agents.",
        "",
        "### Highlights",
        "",
    ]
    lines += [f"- {item}" for item in highlights]
    lines += [
        "",
        "### Server",
        "",
        "Pull the image:",
        "",
        "```bash",
        f"docker pull ghcr.io/vishalsng112/vira-server:{release.version}",
        "```",
        "",
        "Or use the release Compose file:",
        "",
        "```bash",
        "docker compose --env-file .env -f compose.yaml pull",
        "docker compose --env-file .env -f compose.yaml up -d",
        "```",
        "",
        "### Companion",
        "",
        "Download the build for your platform. Android uses the APK; iOS is",
        "unsigned; Linux uses the AppImage; Windows and macOS use ZIP archives.",
        "",
        "### Downloads",
        "",
    ]
    lines += _downloads_table(assets)
    lines += ["", "### Verify", "", "```bash", f"sha256sum -c {release.checksums}", "```", ""]
    if section:
        changelog = "\n".join(
            f"#### {line[4:]}" if line.startswith("### ") else line
            for line in section.splitlines()
        )
        lines += ["### Changelog", "", changelog, ""]
    lines += [
        "**Full changelog:** "
        "https://github.com/Vishalsng112/VIRA/blob/main/docs/project/CHANGELOG.md",
    ]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"
    print(text, end="")
    return 0


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_checksums(release: Release, root: Path) -> None:
    files = sorted(
        path for path in root.iterdir()
        if path.is_file()
        and path.name != release.checksums
        and not path.name.endswith("-release-manifest.json")
        and path.name.startswith("vira-")
    )
    lines = [f"{_sha256(path)}  {path.name}" for path in files]
    (root / release.checksums).write_text("\n".join(lines) + "\n", encoding="utf-8")


def assets(tag: str, dist: str = "dist", write_checksums: bool = False) -> int:
    release = parse_tag(tag)
    root = Path(dist)
    if not root.exists():
        print(f"release assets: missing directory {root}", file=sys.stderr)
        return 1
    if write_checksums:
        _write_checksums(release, root)
    missing = [name for name in _expected_assets(release) if not (root / name).is_file()]
    if missing:
        for name in missing:
            print(f"release assets: missing {name}", file=sys.stderr)
        return 1
    print(f"release assets: {len(_expected_assets(release))} files verified in {root}")
    return 0


def manifest(tag: str, dist: str = "dist") -> int:
    release = parse_tag(tag)
    root = Path(dist)
    files = []
    if root.exists():
        for path in sorted(root.iterdir()):
            if path.is_file() and path.name.startswith("vira-"):
                files.append({
                    "name": path.name,
                    "size": path.stat().st_size,
                    "sha256": _sha256(path),
                })
    print(json.dumps({
        "product": "vira",
        "tag": release.tag,
        "version": release.version,
        "title": release.title,
        "prerelease": release.prerelease,
        "assets": files,
    }, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    check_parser = sub.add_parser("check")
    check_parser.add_argument("tag")
    check_parser.add_argument("--github-output")

    notes_parser = sub.add_parser("notes")
    notes_parser.add_argument("tag")
    notes_parser.add_argument("--dist")

    assets_parser = sub.add_parser("assets")
    assets_parser.add_argument("tag")
    assets_parser.add_argument("--dist", default="dist")
    assets_parser.add_argument("--write-checksums", action="store_true")

    manifest_parser = sub.add_parser("manifest")
    manifest_parser.add_argument("tag")
    manifest_parser.add_argument("--dist", default="dist")

    args = parser.parse_args()
    if args.command == "check":
        return check(args.tag, args.github_output)
    if args.command == "notes":
        return notes(args.tag, args.dist)
    if args.command == "assets":
        return assets(args.tag, args.dist, args.write_checksums)
    return manifest(args.tag, args.dist)


if __name__ == "__main__":
    raise SystemExit(main())
