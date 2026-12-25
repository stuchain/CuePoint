# Release Deployment Runbook

The one runbook for releasing CuePoint's Electron desktop app: how versions are set, what CI builds, how the macOS app is signed, what to test, and how to publish and announce.

## Where things stand

- **A release is a tag (DIST-04).** Pushing `vX.Y.Z` or `vX.Y.Z-test.N` runs `.github/workflows/release.yml`, which builds nothing: it publishes the downloads that the tagged commit's push to `feature` already built and tested (DEC-327), as one GitHub release (see [Publish](#publish)). Nothing is uploaded by hand.
- **The app updates itself (DIST-06, DIST-07).** Windows and macOS builds check GitHub's release list at launch and every 4 hours, choose a release by DEC-145's rule, and install it on **Restart now** or at quit. Linux shows a download link. The release you publish is the update: there is no appcast, no feed to upload and no step beyond [pushing the tag](#publish). See [Updates](#updates) and `docs/development/update-system.md`.
- **Windows builds are unsigned.** The macOS build is unsigned too: it carries only an ad hoc signature (DEC-170). A Developer ID signature and notarization would be added later, and the hooks do it only when credentials are present (see [Signing and notarizing](#signing-and-notarizing)).

## Release types

CuePoint follows [Semantic Versioning](https://semver.org). The cadence below is a target, not a promise.

| Type | Version | Contents | Target cadence |
| --- | --- | --- | --- |
| Major | `X.0.0` | Breaking changes to data formats or interfaces, major features. Needs a migration note. | Every 6-12 months |
| Minor | `X.Y.0` | New features, backward compatible. | Every 1-3 months |
| Patch | `X.Y.Z` | Bug fixes and security patches. No new features. | As needed |
| Hotfix | A patch shipped out of cycle | A critical fix (security, data loss, crash) that cannot wait. Skip the planning phase; keep the release gates. | Immediately |
| Test build | `X.Y.Z-test.N` | A GitHub pre-release for testers. The website offers only normal releases. | As needed (DEC-145) |

For breaking changes, see the [Breaking Change Policy](../policy/compatibility.md) and the [Deprecation Policy](../policy/compatibility.md).

## Updates

An installed build reads GitHub's list of published releases and chooses one by the rule in DEC-145. The rule compares versions by SemVer precedence:

- A test build (`X.Y.Z-test.N`) is offered the highest version above its own, test or normal.
- A normal build is offered the highest normal version above its own, never a test version.
- No build is ever offered a lower version.

What that means when you release:

- **Pushing the tag is the whole release.** `release.yml` collects the built files, uploads them and the manifests (`latest.yml`, `latest-mac.yml`, `latest-linux.yml`) and publishes. The updater reads the published release; a draft is invisible to it.
- **Installing a test build by hand.** A test version is never offered to a normal build, and no setting turns tests on. A tester downloads the installer from the pre-release's page and installs it as in the [user guide](../user-guide/getting-started.md#install) (on a Mac, clear the quarantine flag as that page says). From then on the build updates itself to newer test or normal releases. A tester who takes a normal release becomes a normal user and must install a test build by hand again.
- **The first build with the updater is installed by hand by everyone.** Nothing released before it can update itself, so every existing user, tester included, downloads it and installs it over the old copy once.
- **Windows and Mac install the same way.** The install starts only at the end of the quit cleanup, through `quitAndInstall` on Windows and a detached script on a Mac (DEC-224). A quit that hits the 5 second limit installs nothing; the update installs at the next quit.
- **Linux is told, not updated.** The AppImage is replaced by hand (DEC-174).
- **Test versions without a release.** For a packaged test version only, `CUEPOINT_UPDATE_FEED` points the updater at a folder served over HTTPS (or HTTP on localhost) that holds `releases.json` and the files, for example from `python -m http.server`. A normal version ignores it.
- **Withdrawing a release.** Turn it back into a draft; see the [Rollback Runbook](rollback.md).

## Prepare the release

### Version

The version lives in `src/cuepoint/version.py` (`__version__`). The desktop `apps/desktop-electron/package.json` `version` (what `app.getVersion()` answers) must equal `__version__`, in the scheme `X.Y.Z` / `X.Y.Z-test.N`.

1. Set `__version__` in `src/cuepoint/version.py`.
2. Set `version` in `apps/desktop-electron/package.json` to the same string.
3. Run `python scripts/check_desktop_version_coupling.py`. It fails if the two differ.
4. Run `python scripts/validate_version.py` after you tag (see [Publish](#publish)), not before. It checks that the version is SemVer and that its base (`X.Y.Z`) matches the latest `v*` git tag. Until the new tag exists, the latest tag is the previous release, so this check, and the `release-gates.yml` job that runs it (R001), is expected to fail on the version-bump commit. Do not wait for R001 to go green before you tag.

### Changelog

Add the changes to `docs/release/CHANGELOG.md` under the new version. `python scripts/validate_changelog.py` fails unless the changelog has an entry for the current version or a non-empty `[Unreleased]` section. See the [Changelog Policy](../policy/compatibility.md).

### Release notes

Write the release notes from the template below. Keep the highlights, fixes and known issues. Link known issues to [Troubleshooting](../user-guide/troubleshooting.md) where there is a workaround.

### Known issues

[Known issues](known-issues.md) is the list a release ships with. Before you tag, read each entry against the code and drop the ones this release fixes, add what the acceptance checks found that is not a blocker, and link the list from the version's changelog section. The changelog section is the release notes (DEC-178), so its link is the full `https://github.com/stuchain/CuePoint/blob/main/docs/release/known-issues.md` address, which also works on the GitHub release page.

### Dating the version

A version's changelog heading is `## [X.Y.Z] - YYYY-MM-DD`, and the website's changelog page refuses a version heading without a date. While a release is being prepared its notes sit under `## [Unreleased]`, which needs no date. On tag day, in the same commit that sets the version, rename `## [Unreleased]` to `## [X.Y.Z] - <that day>` and add a new empty `## [Unreleased]` above it.

## What CI builds

Four workflows build the desktop app, one per system: `desktop-windows.yml`, `desktop-linux.yml`, `desktop-macos-arm64.yml` (Apple Silicon) and `desktop-macos-x64.yml` (Intel). Each calls `desktop-leg.yml` (Node 22, Python 3.12). They run on pushes to `feature` and `phase_*` branches (not `main`, which is the commit `feature` already built), on pull requests to `main` and `feature`, and by hand (`full: true` runs the whole suite). Pushes and pull requests that only touch `apps/website/**` or `apps/promo-video/**` skip them.

`scripts/ci_mode.py` decides what a run is:

| Mode | When | End-to-end tests |
| --- | --- | --- |
| Candidate | a push to `feature` while the version in `version.py` has no `v` tag (or the tag is on that commit) | the whole suite on the packaged app, in parts (Linux 3, Windows 3, Apple Silicon 2, Intel 3); the Beatport sign-in spec also on the development build |
| Full | run by hand with `full: true`, as the nightly does | the whole suite on the development build, in parts; `@packaged-smoke` on the packaged app |
| Push | every other push or pull request | the same as Full on Windows and Linux; a Mac runs only the core specs (the `core` list in `scripts/e2e_timings.json`) on the development build |

In order, a leg:

1. Installs Python (`requirements.txt`, `requirements-dev.txt`) and desktop dependencies (`npm ci` in `apps/desktop-electron` and in `renderer`).
2. Lints and typechecks the renderer, and runs its unit tests on the Linux leg only (plain JavaScript in jsdom, the same everywhere), then typechecks and builds the Electron shell.
3. Builds the engine sidecar with `python scripts/build_engine_sidecar.py`, which packages it with PyInstaller and smoke-tests `/health`.
4. Runs `scripts/check_no_qt.py`.
5. Fetches the mpv player sidecar (`fetch_player_sidecar.py`; it does nothing on Linux, which pins no binary), then runs its import (`--check-imports`: on Windows every DLL `mpv.exe` needs is shipped beside it or a system DLL; the Vulkan loader `vulkan-1.dll` is shipped, not left to the GPU driver), format-decode and waveform-analysis checks and `check_bundled_licenses.py`.
6. Runs the Electron main-process tests (`npm test`), the player sidecar tests, the engine health smoke (`scripts/smoke_engine_health.py`) and `check_desktop_version_coupling.py`.
7. Installs Playwright Chromium and, unless this is a candidate, runs the end-to-end suite against the development build (`npm run test:e2e`; on Linux under Xvfb, with a distribution mpv and a PulseAudio null sink), split into parts of about equal time (`scripts/e2e_parts.py`): the leg runs part 1 and the `desktop-e2e-part` jobs run the others on their own runners at the same time (DEC-310, DEC-327). Specs tagged `@dom-only` (the axe accessibility scan) run only on the Linux leg of a development-build run; a candidate runs them on all four packaged apps. The engine unit tests are not run here: `release-gates.yml` runs them on all three systems.
8. When the `SENTRY_AUTH_TOKEN` repository secret is set, writes debug ids into main's and the renderer's JavaScript (`sentry-cli sourcemaps inject`) and uploads their source maps to the `electron` project of the `cuepoint` Sentry organization under release `cuepoint@<version>` and `dist` the first seven characters of the commit. Each OS leg uploads its own. Without the secret (a fork, a run that cannot read it) the step is skipped. Then deletes every `.map` under `electron-dist` and `renderer/dist`; electron-builder also excludes them, and `npm run pack` followed by `npx asar list release/linux-unpacked/resources/app.asar | grep '\.map$'` should print nothing.
9. Builds the installers with `npm run package -- <chip flag>` (electron-builder alone, never publishing; `npm run dist` builds first, which would replace the files that carry the debug ids): a DMG and a zip on macOS, an NSIS installer on Windows, an AppImage on Linux. The Mac legs pass `--arm64` or `--x64`. Output goes to `apps/desktop-electron/release/`. File names carry the system and chip (`CuePoint-<version>-mac-arm64.dmg`, `-mac-x64.zip`, `-win-x64-setup.exe`, `-linux-x86_64.AppImage`). Beside them electron-builder writes the `.blockmap` files and the update manifest (`latest.yml`, `latest-mac.yml`, `latest-linux.yml`). The `publish` entry in `package.json` (the generic provider) exists only so it writes these; its URL is not used at run time, and nothing is uploaded by a build. The two Mac manifests each name one chip, and `scripts/merge_update_manifests.py arm64.yml x64.yml -o latest-mac.yml` merges them into the one the updater reads.
   After packaging, the leg finds the unpacked app (`release/win-unpacked/CuePoint.exe`, `release/linux-unpacked/cuepoint`, or the `.app` in `release/mac-arm64/` or `release/mac/`), checks that no source map shipped inside `app.asar`, and runs Playwright against that app (`CUEPOINT_E2E_EXECUTABLE`, read by `e2e/support/launchApp.ts`): the specs tagged `@packaged-smoke` (start, import, play, export, quit). A candidate's leg runs none there: it uploads the unpacked app as `packed-app-<leg>` (a tar, so the Mac bundle keeps its symlinks; kept 3 days), and the `desktop-packed-part` jobs run the whole suite against it, in parts that each run every spec once between them, at most five Mac jobs at a time.
10. Writes checksums with `python ../../scripts/generate_sha256_sums.py release --leg <leg>`, which hashes the files at the top of `release/` (not the unpacked app folders) and writes `SHA256SUMS-<leg>.txt` (SHA-256, one line per file) in that folder, so no file needs renaming.
11. Uploads `apps/desktop-electron/release/**` as the artifact `desktop-electron-<leg>` (`windows-x64`, `linux-x64`, `macos-arm64`, `macos-x64`).
12. On a candidate, the Sentry upload in step 8 is required rather than best-effort (a missing secret fails the leg), and the leg also uploads `release-<leg>` for 14 days: only the files at the top of `release/` that a release holds (`CuePoint-*` installers, dmg, zip, AppImage and block maps, `latest*.yml` and `SHA256SUMS-<leg>.txt`). `release.yml` publishes these.

`scale.yml` (the speed budgets) measures Windows and Linux at 50,000 tracks on a candidate push, and all four systems nightly, weekly and when run by hand; each leg's work is in two jobs. A reading that misses only its budget is taken again, up to three times in all (`scripts/measure_again.py`).

`nightly.yml` (19:17 UTC, which GitHub starts some six hours late) runs the two Mac workflows with `full: true`, and `scale.yml`, on `feature`'s head when that commit has no green night of them. `ci-retry.yml` re-runs a run's failed jobs, three tries at most, only when every one failed for GitHub's own reasons (no runner, a lost runner, a failed download step), and only for the newest run of its workflow, branch and event (a `build: release` commit's runs are exempt); a failed test is never re-run. The nightly does the same for the runs it starts. Both work only from the default branch (`main`).

Two other workflows gate the same commit:

- `release-gates.yml` (every PR and push to `main`/`feature`, and pushes to `phase_*`): version sync (R001, `validate_version.py`), changelog (R002), SBOM (R003, `generate_sbom.py`), the hashed-install check (see [Reproducible builds](#reproducible-builds)), the licence bundle (R004, `generate_licenses.py`), `ruff check`, the mypy gate (`test_mypy_foundation.py`), `ruff format --check` and `check_file_sizes.py`. It also runs the Qt-removal check and the dead-code guard (`audit_dead_code.py --check`). On pushes it also runs the unit tests (in parallel with pytest-xdist, then the `serial`-marked ones alone), the integration, system and regression tests on Linux (Python 3.11 and 3.12), macOS and Windows (3.12), with a 35% coverage floor on 3.12. A push runs the Python suite here and nowhere else.
- `test.yml` runs on pull requests only: lint, format, type check and `python scripts/run_tests.py --all --coverage --no-slow`.

Neither workflow, nor a desktop workflow, starts for a push or pull request that only touches `apps/website/**` or `apps/promo-video/**`. A newer push to a pull request or `feature` cancels the run still going for the older one; `main` and tags never cancel, and nor, for the desktop workflows, Release Gates and Scale, does a later push cancel the run of a `build: release ...` commit. A push to `main` runs no desktop build.

`security-scan.yml` runs `pip-audit` on the runtime, pinned build and development requirements on pushes, pull requests and weekly.

## Signing and notarizing

electron-builder signs and notarizes the macOS app through two hooks in `apps/desktop-electron/package.json`:

- `afterPack`: `build/signNestedBinaries.cjs` signs the code that electron-builder does not treat as part of the app, inside out, with the hardened runtime: the mpv player (`Contents/Resources/player/mpv.app`) and the engine sidecar (`Contents/Resources/engine/*`). It needs `CSC_NAME` or `CUEPOINT_SIGN_IDENTITY`.
- `afterSign`: `build/notarize.cjs` submits the signed app to Apple's notary service with `notarytool` and staples the ticket. It needs either the Apple ID credentials or the App Store Connect API key.

With no credentials, both print a note and skip, and the build is unsigned. That is what CI produces today, because no workflow sets credentials. Gatekeeper blocks an unsigned macOS build on other Macs until the user clears the quarantine flag (see the user guide's [getting started](../user-guide/getting-started.md)). For a distributable build, set the variables in [Key and Certificate Management](key-management.md) and run `npm run dist` on a Mac. The entitlements are in `apps/desktop-electron/build/entitlements.mac.plist` and `entitlements.mac.inherit.plist`.

### Checking a macOS build

Notarization fails late, so check the bundle first. CI builds the app for both chips (DIST-02), and electron-builder writes each to its own folder: `release/mac-arm64/` for Apple Silicon and `release/mac/` for Intel.

```bash
python scripts/verify_macos_bundle.py apps/desktop-electron/release/mac-arm64/CuePoint.app
python scripts/verify_macos_bundle.py apps/desktop-electron/release/mac/CuePoint.app
```

With a Developer ID, add `--expect-hardened-runtime` to each:

```bash
python scripts/verify_macos_bundle.py apps/desktop-electron/release/mac-arm64/CuePoint.app --expect-hardened-runtime
python scripts/verify_macos_bundle.py apps/desktop-electron/release/mac/CuePoint.app --expect-hardened-runtime
```

Then check that every Mach-O file in the app is for the folder's chip. A universal file passes if it contains the chip:

```bash
python scripts/check_bundle_arch.py apps/desktop-electron/release/mac-arm64/CuePoint.app --arch arm64
python scripts/check_bundle_arch.py apps/desktop-electron/release/mac/CuePoint.app --arch x64
```

With no Developer ID, electron-builder signs nothing, so the `afterPack` hook (`build/signNestedBinaries.cjs`) signs the whole bundle ad hoc, inside out, with the hardened runtime and the entitlements; that is what makes `codesign --verify --deep --strict` pass (DEC-170). The two Mac desktop workflows run both checks that way (without `--expect-hardened-runtime`) after packaging, and every leg then runs end-to-end specs against its packaged app (see step 9 above).

`verify_macos_bundle.py` checks for stray files that make a bundle unsignable, signatures on every Mach-O binary, the hardened runtime on the app and both sidecars, the entitlements Electron needs, and `codesign --verify --deep --strict`. It does not say the app is notarized. After notarization, `xcrun stapler validate <app>` confirms the ticket is stapled.

## Test before you publish

### Automated

CI covers these on every push. To run them locally first, from the repository root unless noted:

```bash
python scripts/run_tests.py --all --no-slow
ruff check src/ && ruff format --check src/
python scripts/check_no_qt.py
python scripts/validate_version.py && python scripts/validate_changelog.py
python scripts/check_desktop_version_coupling.py
cd apps/desktop-electron/renderer && npm run lint && npm test && npm run typecheck
cd apps/desktop-electron && npm test && npm run typecheck && npm run test:e2e
```

### Security gate

Before you tag, confirm:

- **Dependencies are clean.** The `security-scan.yml` run on the release commit passes.
- **Logs are redacted.** `LogSanitizer` (`cuepoint.utils.logger`) redacts user paths and secrets. `src/tests/unit/utils/test_step6_logging.py` covers path redaction.
- **Secure defaults hold.** `ProductConfig.redact_paths_in_logs` defaults to true (`src/tests/unit/test_secure_defaults.py`).
- **XML size is capped.** The readers that build the whole tree (the command line's) reject a file over `MAX_XML_SIZE_BYTES` (100 MiB); the streaming readers the desktop app uses (import, refresh, export) reject one over `MAX_LIBRARY_XML_BYTES` (4 GiB), with the error code `LIBRARY_XML_TOO_LARGE` (DEC-311). `test_parse_rekordbox_rejects_oversized_xml` and `test_rekordbox_size_limits.py` cover them.
- **Privacy controls work.** **Help > Privacy...** offers clear cache and clear logs, now or on exit.

For vulnerability reports, see the [Security Response Process](../security/security.md).

### Manual, on the built installers

Take the installers from the CI artifacts and test on a clean user account or machine for each platform you ship (macOS, Windows, and Linux if you publish the AppImage).

The checks below are rows of [the v1 acceptance checklist](v1-acceptance.md), which also holds every check owed from earlier phases and the screen-reader pass. `v1.0.0` is not tagged while a row there is owed or failing; `release.yml` runs `python scripts/check_acceptance.py --release` for a normal tag (never for a test tag).

- **Install.** macOS: open the DMG, drag CuePoint to Applications, and confirm Gatekeeper's prompt for an unsigned build (DEC-170) and that the steps in the user guide clear it. Windows: run the installer and confirm the shortcut. Linux: make the AppImage executable and run it.
- **Launch.** The main window appears and the engine starts (no engine error on screen).
- **Happy path.** In **Library**, import a Rekordbox XML export, run **Match all** on a playlist of about 10 tracks in **Clean**, review a match, and use **Export review list...** to save a file. Quit and relaunch, and check the library is still there.
- **Player.** Play a track, and check that its waveform draws (this covers the bundled mpv).
- **Errors.** Cancel a run partway and check nothing is corrupted. Try an invalid XML file and check that an error message appears. Try matching with the network off and check that the error is clear.
- **Help menu.** **About CuePoint...** shows the right version. **Export support bundle...** writes a bundle.
- **Uninstall and reinstall** on Windows, and check behaviour is the same.
- **Update from the previous release.** Install the previous release by hand (clear the quarantine flag on a Mac), publish the new one, and launch the old copy. Within about a minute (the first check runs 10 seconds after the window shows) the status strip says the new version is ready. **Restart now** installs it and CuePoint opens as the new version, with the library and settings unchanged and no old CuePoint, engine or mpv process left. Then repeat with **Later** and quit: the update installs at quit, once the player and engine have stopped (if that takes over 5 seconds, it installs at the next quit instead). Do this on Windows, an Apple Silicon Mac and an Intel Mac. On a Mac, check that no Gatekeeper prompt appears, and that an app in a folder you cannot write shows **Download** instead. On Windows, note whether SmartScreen asks. If an install does not take, the next launch says so (and on a Mac the log is `install.log` in the updates folder under the user data folder). This run is made for each release and recorded with it; it is not part of the automated checks.

Record the commit, the platforms tested and anything odd in the release notes' known issues.

## Publish

**Push the tag.** Everything below happens in `.github/workflows/release.yml`.

1. For a normal release, merge to `main` first (the gate refuses a normal tag on a commit `main` does not contain, DEC-177). A test tag need not be on `main`, but it must be on a commit pushed to `feature` as a candidate: a release publishes only what that push built. Set the version (see [Version](#version)), and add a changelog section headed `## [X.Y.Z]` or `## [X.Y.Z-test.N]` for it. The section must exist and have text before the tag is pushed: it becomes the release notes (DEC-178), and `scripts/release_notes.py <version>` fails without it. `[Unreleased]` is never used for a tag, so rename it to the version in the same commit.
2. Wait for the push to `feature` to be green (the four desktop workflows, Release Gates and, for a normal tag, Scale). Tag **that very commit**: the one `feature` pushed, so bring it to `main` by fast-forward, not with a merge commit. Its files are kept 14 days. A commit that touches only the website has no such runs and cannot be released. Then push the tag: `git tag vX.Y.Z <commit>` and `git push origin vX.Y.Z`. Use `vX.Y.Z-test.N` for a test build.
3. The workflow runs, in this order:
   - **Gate.** `validate_version.py --tag` (the tag is `v` plus `version.py`'s version, in the scheme), the changelog section, and, for a normal tag, that the commit is on `main` (`git merge-base --is-ancestor`; DEC-177). A test tag need not be on `main`, but Collect finds files only for a commit pushed to `feature` as a candidate.
   - **Collect.** `scripts/release_collect.py` waits (two hours at most) for this commit's push runs on `feature`, and the release takes the four `release-<leg>` artifacts from them. It stops at once for a run whose latest attempt was no candidate (its packed-part or scale jobs did not all pass) or whose files have expired, and after 15 minutes without a run. A red run is linked at once and has 15 minutes to be re-run (by `ci-retry.yml` or by hand) before the Release stops; a re-run that is going is waited for. If the Release stopped on a run that was only GitHub's fault, re-run that run's failed jobs, then re-run the Release.
   - **Check the Macs.** Both Mac apps, unpacked from the zip, pass `verify_macos_bundle.py` (without `--expect-hardened-runtime`) and `codesign --verify --deep --strict`. Nothing is signed with a certificate (DEC-170); the ad hoc signature is what is verified.
   - **Publish.** Merges the two Mac manifests into one `latest-mac.yml`, creates the release as a **draft** with the notes, uploads every file, and only then publishes it: a pre-release (not latest) for a test tag, the latest release for a normal tag. A failure at any step leaves at most a draft, which the updater never reads.
4. Check the release (see [After release](#after-release)): the four installers, their block maps, `latest.yml`, `latest-mac.yml`, `latest-linux.yml` and the four `SHA256SUMS-<leg>.txt` files are attached, and a checksum matches (see [Checksums](key-management.md#checksums)).
5. Announce it (below).

If a run on `feature` or a job of the Release failed for a passing reason, re-run its failed jobs; the tag stays. If the code has to change, delete the draft release and the tag (`git push --delete origin vX.Y.Z`), push the fix to `feature`, and tag the new commit once it is green. A published release is not re-published by the workflow.

### The mpv archives

Builds fetch the pinned mpv archives from CuePoint's own release `sidecar-mpv-<mpv version>` first and from mpv's rolling release second (DEC-175), so a tag builds on any day. Run the **Mirror player sidecar** workflow (Actions, run manually) once for every mpv pin, after `python scripts/fetch_player_sidecar.py --update-manifest` is merged. It downloads each pinned archive, checks its SHA-256 and attaches it to a pre-release of that name. The tag is outside the version scheme, so the updater never offers it. It runs on a GitHub runner, so nobody uploads the archives by hand. The pinned Vulkan loader archive (the manifest's `vulkan_loader`, from LunarG) is mirrored by the same workflow's own job on its own pre-release, `sidecar-vulkan-<loader version>`, so it is mirrored once per loader version; builds try that mirror first and LunarG second, and a mirror copy that fails the pin falls back to LunarG. Pin or refresh it with `fetch_player_sidecar.py --update-vulkan-loader` first. A hash mismatch from either source fails the build.

### When the workflow cannot build it

Only for a release the workflow cannot build. Publish a green commit's artifacts by hand:

1. For a normal release, merge to `main` (a test build need not be on `main`, but its commit must have been pushed to `feature` as a candidate) and wait for green runs of the four desktop workflows on the release commit's push to `feature`.
2. Tag that commit and push the tag as above (the tag starts the workflow; if it cannot run, push it only once the release is ready). Run `python scripts/validate_version.py`; it passes once the tag matches `version.py`.
3. Download each run's `release-<leg>` artifact. Each leg's `SHA256SUMS-<leg>.txt` already has its own name. Merge the two Mac manifests with `scripts/merge_update_manifests.py arm64.yml x64.yml -o latest-mac.yml`. Check each checksum file against its files (see [Checksums](key-management.md#checksums)). For a normal release, check that the macOS build says what it is (see [Checking a macOS build](#checking-a-macos-build)).
4. Create the GitHub release from the tag. Paste the release notes, attach the installers, block maps, manifests and the checksum files, and mark a test build as a pre-release. Mark a normal release as latest.

## Release notes and announcement templates

Use these for the GitHub release body and the announcement. Replace every `[placeholder]`, and delete sections you do not need.

Release notes:

```markdown
## CuePoint [version]

**Release date**: [date]

### Summary
[One or two sentences.]

### Added
- [New feature]

### Changed
- [Changed behaviour]

### Fixed
- [Bug fix]

### Security
- [Security fix]

### Performance
- [Improvement]

### Known issues
- [Issue and workaround]

### Upgrade notes
[Only if needed: steps and breaking changes.]

### Download
- **macOS**: [DMG link]
- **Windows**: [installer link]
- **Linux**: [AppImage link]

Checksums are in `SHA256SUMS-windows-x64.txt`, `SHA256SUMS-macos-arm64.txt`, `SHA256SUMS-macos-x64.txt` and `SHA256SUMS-linux-x64.txt` on the release.

### Full changelog
https://github.com/stuchain/CuePoint/blob/main/docs/release/CHANGELOG.md

### Support
- Report a bug: https://github.com/stuchain/CuePoint/issues/new?template=bug_report.yml
- Ask a question: https://github.com/stuchain/CuePoint/discussions
```

Announcement (Discussions or other channels):

```markdown
# CuePoint [version] released

We have released CuePoint [version].

## What is new
- [Highlight 1]
- [Highlight 2]

## Fixes
- [Fix 1]

## Download
Get it from the GitHub release: [release URL]. Windows and macOS builds offer it inside the app; on Linux, or on an earlier version, install it over your current version.

## Breaking changes
[Only if applicable, with the migration steps.]

## Feedback
Report issues at https://github.com/stuchain/CuePoint/issues. Thank you for using CuePoint.
```

Tips: use plain language, do not oversell, say how to install, and thank people. For a short post on social media, give the version, one highlight and the download link.

## After release

- Check that each installer downloads, and install one on a clean machine.
- Check that an installed copy of the previous version offers the new one (see the update run under [Manual, on the built installers](#manual-on-the-built-installers)).
- Watch new issues and Discussions for 24-48 hours. Triage by the [Support SLA](../policy/support-sla.md).
- If the release is broken, follow the [Rollback Runbook](rollback.md). For a live incident, see the [Incident Response Runbook](incident-response-runbook.md).
- Write down what went wrong or slowly, and plan the next release.

## The website

The website, <https://usecuepoint.com>, is built from `apps/website/` by `.github/workflows/website.yml` and
deployed to GitHub Pages (Pages source: **GitHub Actions**) only from the `website` branch (DEC-235).
To publish site changes that are on `feature`, run `git push origin feature:website`; the branch never
has commits of its own. If the push changes no file the workflow watches, run **Website** by hand on
`website` from the **Actions** tab. A release dispatches the same workflow after it publishes, so the
download page lists the new version. To undo a publish, move `website` back to the previous commit.

The DNS records live at Papaki: four A and four AAAA records for GitHub Pages, `www` as a CNAME to
`stuchain.github.io.`, and the TXT records `_github-pages-challenge-stuchain` and
`google-site-verification`, which keep the domain verified with GitHub and Google. Keep all of them.
The old `gh-pages` branch is kept as it was and is no longer served.

## Reproducible builds

Reproducible here means the engine sidecar is built from pinned inputs, and the dependency install is checked against hashes. It does not mean bit-identical installers.

- **Pinned inputs.** `requirements-build.txt` pins every runtime dependency and the build tool (PyInstaller 6.17.0). The sidecar is described by `build/engine-sidecar.spec`, and `scripts/build_engine_sidecar.py` runs it. The mpv player is pinned by SHA-256 in `scripts/player_sidecar_manifest.json`, and `fetch_player_sidecar.py` refuses a binary that does not match.
- **Hashed-install gate.** `release-gates.yml` generates `requirements-build-hashed.txt` with `python scripts/generate_requirements_hashes.py` (it needs `pip-tools`) and installs it with `pip install -r requirements-build-hashed.txt --require-hashes`. The job fails if any package does not match its hash. Run the same two commands locally to reproduce the check.
- **Build locally.** Install `requirements-build.txt`, then run `python scripts/build_engine_sidecar.py`, then `npm run pack:full` or `npm run dist` in `apps/desktop-electron` (`pack:full` also builds the sidecar and fetches mpv). Set `CUEPOINT_BUILD_COMMIT` to a commit (the full or the short hash) before the sidecar build and the desktop build if you want the app, the engine and Sentry to name it (`dist`); without it a local build records no commit and About says "not recorded". To upload source maps by hand, run `npx sentry-cli sourcemaps inject electron-dist renderer/dist` after `npm run build`, upload with `sentry-cli sourcemaps upload --release cuepoint@<version> --dist <first 7 of the commit> electron-dist renderer/dist`, delete the `.map` files, and then package with `npm run package`: `npm run pack` and `npm run dist` build again first, which discards the injected debug ids. Local builds differ from CI in OS patch level, Python micro version, timestamps and signing.
- **Provenance.** Record the commit SHA, the CI run and the tool versions in the release notes for a release you publish. Nothing writes this automatically.

## Related documents

- [Key and Certificate Management](key-management.md)
- [Rollback Runbook](rollback.md)
- [Incident Response Runbook](incident-response-runbook.md)
- [Changelog](CHANGELOG.md)
- [Known issues](known-issues.md)
