---
name: cuepoint-release
description: Drive a full CuePoint release - survey every commit back to the previous release, write the changelog and release notes, sync README and docs, get CI green, then version, tag, publish the GitHub release, and verify it. Use for release readiness, cutting a release, or troubleshooting release CI; not ordinary feature work or commit-message suggestions.
---

# CuePoint release

Make release work reproducible, auditable, and explicit about external side effects. The source of
truth is `docs/release/release-deployment-runbook.md`; read it first and follow it. This skill is
the order of work and the checks around it, not a second copy of the steps.

Facts that shape every release:

- **A release is a tag (DIST-04).** Pushing `vX.Y.Z` or `vX.Y.Z-test.N` runs
  `.github/workflows/release.yml`: gate, collect the files the tagged commit's push to `feature` built
  (it builds nothing; tag that very commit), Mac checks, then a draft release, upload, and publish. The changelog section `## [version]` must exist first. Hand
  publishing is only for a release the workflow cannot build.
- **There are no update feeds.** The app does not check for updates until Phase 16 (DEC-145). Users
  install a new version by hand from the GitHub release. Never publish an appcast or feed.
- **Windows and macOS builds are unsigned (DEC-170).** The Mac app carries only an ad hoc signature
  (`apps/desktop-electron/build/signNestedBinaries.cjs`). Developer ID signing and notarization
  (`notarize.cjs`) run only if credentials are added later; CI has none today.
- **The mpv archives are mirrored by the `mirror-player-sidecar.yml` workflow** (run once per mpv
  pin, on a runner), and builds fetch from that mirror first (DEC-175).

## Phase 1 - scope and authorization

Determine whether the request is only to inspect or prepare, or also authorizes tagging, pushing,
uploading, creating a GitHub release, or announcing it. Preparation does not authorize those
external actions. Ask immediately before any missing authorization.

Inspect the branch, `git status`, the target version and tag, and the target platforms. Do not
release from an unexplained dirty worktree, and do not release a commit whose CI is red.

## Phase 2 - survey the change set

Everything downstream, the changelog, the release notes and which documents to update, comes from
one reading of what changed. Baseline is the previous release tag; for a stable release skip
`-test` tags, because users may have skipped every test build.

```bash
git fetch --tags
TARGET=v1.2.3
BASELINE=$(git tag --list 'v*' --sort=-creatordate | grep -v -- '-test' | grep -vxF "$TARGET" | head -1)
echo "baseline: $BASELINE"
git log --no-merges --pretty='%s' "$BASELINE..HEAD" | sed 's/(.*)//; s/:.*//' | sort | uniq -c | sort -rn
git log --no-merges --pretty='%h %s' "$BASELINE..HEAD"
git log --no-merges --name-only --pretty=format: "$BASELINE..HEAD" \
  | grep -E '^(src|apps|docs|scripts|\.github)/' | cut -d/ -f1-2 | sort | uniq -c | sort -rn
```

Sort by `creatordate`, not by version, and confirm the baseline really is the release this one
follows (a deleted tag drops out of the list). For a test build, use the immediately preceding
release of any kind.

Produce a work list before editing: every commit is either user-facing (it belongs in the
changelog) or consciously excluded as internal; which documents the touched areas imply; anything
architectural enough to need an ADR.

## Phase 3 - changelog and release notes

- `docs/release/CHANGELOG.md` is the source. Follow `docs/policy/compatibility.md`. Entries
  cover the whole range from the survey, written for the person using CuePoint.
- Cut `[Unreleased]` into a dated version section as part of an authorized release.
  `python scripts/validate_changelog.py` fails unless the changelog has an entry for the current
  version or a non-empty `[Unreleased]`.
- Release notes are written by hand from the template in the runbook ("Release notes and
  announcement templates"). There is no generator script. Link known issues to
  `docs/user-guide/troubleshooting.md` where there is a workaround.

## Phase 4 - sync docs and README

Drive this from the touched areas in the survey.

- `README.md`: features, install and quickstart steps, supported platforms, any version or
  download reference.
- User-facing docs, `docs/user-guide/` first, for any behavior changed in this release. Refresh
  `docs/user-guide/troubleshooting.md` (known issues and workarounds) and
  `docs/user-guide/support-policy.md` (supported systems and versions), since they describe the
  release users are about to install.
- ADRs for architectural change.

`docs-check.yml` runs a lychee link check over `docs/` and `.github/` and fails on dead links. Fix
the link or the reference; use `.lycheeignore` only for external URLs that are not live yet.

## Phase 5 - version and coupling

The version is `__version__` in `src/cuepoint/version.py`. The desktop `package.json` `version`
must equal it (scheme `X.Y.Z` / `X.Y.Z-test.N`). Set both to the same string, then:

```bash
python scripts/check_desktop_version_coupling.py   # fails if the two differ
```

Run `python scripts/validate_version.py` after Phase 8 tags the commit, not now. It checks that
the version is SemVer and that its base matches the latest `v*` tag, so until the new tag exists it
fails, and `release-gates` R001 (which runs it) is expected to be red on the version-bump commit.

## Phase 6 - local gates

From the repository root unless noted. Run the full Python suite and the desktop suites before
declaring a release candidate ready.

```bash
python scripts/validate_changelog.py
python scripts/check_no_qt.py
python scripts/check_file_sizes.py
python scripts/validate_compliance.py
python scripts/run_tests.py --all --no-slow
ruff check src/ && ruff format --check src/
python -m pytest src/tests/integration/test_mypy_foundation.py -q
cd apps/desktop-electron/renderer && npm run lint && npm run typecheck && npm test
cd apps/desktop-electron && npm test && npm run typecheck && npm run test:e2e
```

For packaging, `npm run pack:full` (engine sidecar, mpv, unpacked app) or `npm run dist` in
`apps/desktop-electron` build locally. CI's artifacts, not a local build, are what you publish.
A macOS bundle can be checked with
`python scripts/verify_macos_bundle.py <CuePoint.app> --expect-hardened-runtime`.

## Phase 7 - get CI green

No tag until the release commit is green, except that `release-gates` R001 stays red until the tag
exists (Phase 5). On the branch, check these workflows:
`desktop-electron` (all three operating systems), `test`, `release-gates`, `compliance-check`,
`docs-check`, `license-compliance`, `security-scan`.

```bash
gh run list --branch "$(git branch --show-current)" --limit 15
gh run view <run-id> --log-failed
```

Treat a red run as a release blocker. Recurring causes, to check before deep debugging:

- **`npm ci` lockfile drift.** `npm ci` fails when `package-lock.json` disagrees with
  `package.json`. Refresh with an intentional `npm install` and commit the lockfile.
- **mypy gate and ruff.** `test` and `release-gates` fail on type errors and on `ruff check` /
  `ruff format --check`.
- **`pip-audit` advisories.** `security-scan` fails on a known vulnerability; upgrade, do not
  suppress.
- **Hashed-install gate.** `release-gates` installs `requirements-build-hashed.txt` with
  `--require-hashes`; a requirement change needs the hashes regenerated
  (`scripts/generate_requirements_hashes.py`).
- **Pinned mpv expired.** `fetch_player_sidecar.py` fails when a pinned asset disappears; re-pin
  with `--update-manifest` and review the diff.
- **Dead documentation links.** See phase 4.

Verify current failures yourself; this list is a starting point, not a fixed one.

## Phase 8 - tag and publish (only when authorized)

Follow "Publish" in the runbook:

1. Check the changelog has a non-empty `## [X.Y.Z]` (or `-test.N`) section, then tag the green
   commit: `git tag vX.Y.Z <commit>`, then `git push origin vX.Y.Z`. A test build is
   `vX.Y.Z-test.N`. SemVer with a leading `v`; the `-test` suffix means pre-release. A normal tag
   must be on a commit `main` contains.
2. `release.yml` does the rest: it waits for that commit's green runs on `feature`, checks both Mac apps (ad hoc signature, no notarization),
   creates a draft release with the changelog section as notes, uploads every file and publishes
   (pre-release for a test tag, latest otherwise). Watch the run; a failure leaves at most a draft.
   Each leg's `SHA256SUMS-<leg>.txt` is attached as it is; check one with
   `sha256sum -c --ignore-missing` (macOS: `shasum -a 256 -c --ignore-missing`).
3. Only if the workflow cannot build the release, follow the runbook's "When the workflow cannot
   build it".
4. Announce it with the runbook's template.

Do not hand-edit checksums, SBOMs or licence bundles; generate them (`generate_sha256_sums.py`,
`generate_sbom.py`, `generate_licenses.py`).

## Phase 9 - verify

After publishing, verify rather than assume:

- The release state matches intent: a normal release is published, not a pre-release and not a
  draft; a test build is a pre-release.
- Assets are complete: the macOS DMG, the Windows NSIS installer, the Linux AppImage if you ship
  it, and `SHA256SUMS-<leg>.txt` for each of the four legs, plus `latest.yml`, `latest-mac.yml` and
  `latest-linux.yml`.
- The release body carries this release's changelog entries.
- One installer downloads and installs on a clean machine, and **About CuePoint...** shows the
  right version.
- The website (usecuepoint.com) redeploys after the publish: the release dispatches `website.yml` on
  the `website` branch (DEC-235); check that run is green, so the download page lists the release.

## Sources of truth

- Runbook: `docs/release/release-deployment-runbook.md`. Signing keys and secrets:
  `docs/release/key-management.md`. Withdrawal: `docs/release/rollback.md`. Live incidents:
  `docs/release/incident-response-runbook.md`.
- Known issues and workarounds: `docs/user-guide/troubleshooting.md`. Supported systems:
  `docs/user-guide/support-policy.md`. Support targets: `docs/policy/support-sla.md`.
- Changelog: `docs/release/CHANGELOG.md` and `docs/policy/compatibility.md`.
- Workflows: `desktop-{windows,linux,macos-arm64,macos-x64}.yml` (with `desktop-leg.yml`),
  `release.yml`, `scale.yml`, `nightly.yml`, `ci-retry.yml`, `release-gates.yml`, `test.yml`, `security-scan.yml`,
  `compliance-check.yml`, `license-compliance.yml`, `docs-check.yml`, `website.yml`.
- Versions: `src/cuepoint/version.py` and the desktop `package.json` `version`.
- Reproducible build inputs: `requirements-build.txt`, `build/engine-sidecar.spec`,
  `scripts/player_sidecar_manifest.json`.

## Safety and release invariants

- Keep the Python engine version and the desktop `package.json` `version` coupled.
- Build platform artifacts on their intended OS. A local cross-platform package is not equivalent
  to CI's artifacts.
- Never print or commit signing keys, certificates, passwords, API tokens or environment secrets.
  Do not weaken signature, checksum or notarization checks to make a release pass.
- Record exact failed gates. Do not bypass a required gate without explicit user direction and a
  documented risk.
- A published tag is not retractable in practice. Prefer a forward hotfix over deleting a tag or a
  release, and follow `rollback.md` when withdrawal is genuinely required.

End with a release checklist that walks the phases and distinguishes completed local checks,
CI-only checks, manual platform verification, and any not-yet-authorized publishing step.
