# Release process and cadence

VIRA targets a **monthly release on the first Tuesday**, with patch releases as
needed for security or broken installs. The cadence is a target, not a promise
that every month needs a feature release.

## Versioning

VIRA uses one version for the server and the companion app.

- `VERSION` at the repository root is the source of truth.
- Tags use `vX.Y.Z` or a prerelease suffix such as `v0.8.0-alpha.1`.
- Do not create separate server and client version lines.
- Do not put build numbers in public tags.
- The current line is `0.8.0-alpha.1`.

These files must match `VERSION`:

```text
vira_server/__init__.py
vira_client/pubspec.yaml
vira_server/web/frontend/package.json
docs/project/CHANGELOG.md
```

Everything is below `1.0.0` until the server API and the companion redesign are
stable. Breaking changes are allowed in `0.x`.

## Changelog

`docs/project/CHANGELOG.md` follows [Keep a Changelog](https://keepachangelog.com/):

- keep an `## [Unreleased]` section at the top;
- add user-visible changes under Added / Changed / Fixed / Security;
- move entries into `## [X.Y.Z] - YYYY-MM-DD` when tagging;
- never rewrite a released section except to correct a factual error.

## Release assets

Each unified release contains:

```text
vira-X.Y.Z-source.tar.gz
vira-X.Y.Z-checksums.txt
vira-X.Y.Z-release-manifest.json
vira-companion-X.Y.Z-android.apk
vira-companion-X.Y.Z-ios-unsigned.zip
vira-companion-X.Y.Z-web.zip
vira-companion-X.Y.Z-linux-x86_64.AppImage
vira-companion-X.Y.Z-windows-x64.zip
vira-companion-X.Y.Z-macos-arm64.zip
```

Asset names are lowercase, versioned and stable. The release workflow also
publishes the server image:

```text
ghcr.io/vishalsng112/vira-server:<version>
ghcr.io/vishalsng112/vira-server:<major.minor>   # stable releases
ghcr.io/vishalsng112/vira-server:latest          # stable releases
```

Prereleases get only the exact version tag.

## Release checklist

1. Confirm the roadmap phase and evaluation results are current.
2. Run the server suite:

   ```bash
   python3 -m pytest vira_server/tests -q
   ```

3. Run `python3 -m vira_server doctor` against a clean install.
4. Update `VERSION`, `vira_client/pubspec.yaml`,
   `vira_server/web/frontend/package.json` and `docs/project/CHANGELOG.md`.
   `vira_server.__version__` and runtime metadata are derived from `VERSION`.
5. Validate the release locally:

   ```bash
   python3 scripts/release_tools.py check vX.Y.Z
   python3 scripts/release_tools.py notes vX.Y.Z
   ```

6. Commit and push the version changes, then create a GitHub release with the
   matching tag, for example `v0.8.0-alpha.1`.

   Publishing the release triggers the `Release` workflow. It validates the
   version, runs the server and companion tests, builds the multi-arch server
   image, builds every companion platform, creates checksums and attaches all
   assets to the release.

   To retry, run the workflow manually with the existing release tag.

7. Announce the release with the demo link and any migration steps.

## Release tool commands

```bash
# Validate the unified tag against VERSION and every component
python3 scripts/release_tools.py check vX.Y.Z

# Preview the standard release body
python3 scripts/release_tools.py notes vX.Y.Z

# Verify assets and write the checksum file
python3 scripts/release_tools.py assets vX.Y.Z --dist dist --write-checksums

# Machine-readable release manifest
python3 scripts/release_tools.py manifest vX.Y.Z --dist dist
```

## Hotfixes

For a security or install-blocking bug:

1. branch from the released tag;
2. bump PATCH and add a `### Security` or `### Fixed` entry;
3. run the same checklist;
4. tag and publish;
5. backport to `main` if `main` has moved on.

## VIRA Server compatibility release

The `vira_server` cutover release ships the new server after legacy removal. It must:

- document the removed legacy package and the rollback image tag;
- make `python -m vira_server api` the default container command;
- keep the `vira_server.sdk` plugin import surface stable;
- include the migration CLI, dry-run report and rollback procedure;
- link the cutover document `docs/dev/migration/vira-server-cutover.md`.

Publishing the release and creating the tag are owner-only actions.

Architecture and product decisions are recorded in
[the decision log](decision-log.md). A release should link any decision that
changed public behaviour.

## Response targets

- Security reports: private triage within **2 business days**.
- Bugs and install failures: initial response within **3 business days**.
- Good first issues and feature proposals: initial response within **5 business
  days**.
- Releases: monthly target, with a written note when a month is skipped.

These are targets, not contractual SLAs.
