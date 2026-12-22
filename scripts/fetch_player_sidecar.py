#!/usr/bin/env python3
"""Fetch, verify and install the bundled mpv player sidecar (PLAYER-01, DEC-049).

The engine sidecar is *built* from this repository by ``build_engine_sidecar.py``.
The player sidecar is not ours to build: DEC-049 chose to ship the official
prebuilt ``mpv`` binary and drive it over JSON IPC, so this script's job is to
**acquire** one reproducibly rather than to compile one.

Reproducibly is the whole design. ``scripts/player_sidecar_manifest.json`` pins
an exact release asset per target with its SHA-256, and nothing is installed
until the bytes on disk hash to the pinned value. A mismatch is a hard failure,
never a warning — an unverified media decoder is not something to shrug at.

**The mirror (DIST-04, DEC-175).** Each archive is fetched first from CuePoint's
own release ``sidecar-mpv-<version>``, which holds the pinned archives with the
same SHA-256, so a tag builds on any day; mpv's rolling release is the fallback.
A missing or unreachable mirror falls back; a checksum mismatch from either
source fails outright.

**The rotation problem, and why this script has an update mode.** mpv publishes
no binaries on its stable tags (``v0.40.0`` and friends carry zero assets); the
only first-party builds live on the rolling ``git-release`` tag, whose assets
are replaced whenever CI publishes a new build. A pin therefore has a shelf
life, and when it expires the asset 404s. That case is detected and reported as
what it is, with the command that fixes it, instead of failing as a generic
network error::

    python scripts/fetch_player_sidecar.py --update-manifest

which re-pins every target, refreshes the licence texts, and leaves the diff for
a human to review and commit.

Layout produced (mirroring ``resources/engine/`` so packaging is one pattern)::

    apps/desktop-electron/resources/player/win-x64/mpv.exe
    apps/desktop-electron/resources/player/mac-arm64/mpv.app/Contents/MacOS/mpv

The directory names are electron-builder's `${os}-${arch}` vocabulary, because
that is what `extraResources` expands when packaging.

**The Visual C++ runtime (Windows).** The pinned Windows mpv hard-imports
``MSVCP140.dll``, ``VCRUNTIME140.dll`` and ``VCRUNTIME140_1.dll``, which Windows
does not ship; without them mpv exits at once with 0xC0000135 (Sentry
ELECTRON-5). So a win32 install also copies those three DLLs next to ``mpv.exe``
(app-local deployment, allowed by the redistributable licence) and records each
one's size and SHA-256 in ``installed.json``. They come from the newest Visual
Studio x64 CRT redist folder (found with ``vswhere`` on a Windows host), or from
``--vc-runtime-dir DIR`` / ``CUEPOINT_VC_RUNTIME_DIR``. On a Windows host, which
is where packaging happens, not finding them is a hard error. On any other host
a win32 target is fetched only for checks, so a missing folder is a loud warning
and the install is left without them; ``--check-imports`` fails on it.

**The Vulkan loader (Windows).** ``mpv.exe`` also statically imports
``vulkan-1.dll``, which Windows does not ship either: GPU drivers install it, and a PC
whose driver does not (the Microsoft Basic Display driver, a very old vendor driver)
has none, so mpv exits with the same 0xC0000135 (Sentry ELECTRON-C). So a win32
install also ships the Khronos Vulkan loader (Apache-2.0) beside ``mpv.exe``. It is
pinned in the manifest's ``vulkan_loader`` section (the LunarG Vulkan Runtime
components archive, SHA-256 checked, mirrored with the mpv archives); the x64
``vulkan-1.dll`` is extracted from it and recorded in ``installed.json``
(``vulkan_loader``). ``--update-vulkan-loader`` fills in or refreshes the pin. The
loader finds no driver on such a PC and mpv carries on with its other renderers;
all it has to do is exist.

Nothing here is committed: ``resources/player/`` is build output, exactly as
``resources/engine/`` is.

Usage::

    python scripts/fetch_player_sidecar.py                 # host platform
    python scripts/fetch_player_sidecar.py --target all    # every pinned target
    python scripts/fetch_player_sidecar.py --verify-only   # re-check an install
    python scripts/fetch_player_sidecar.py --check-formats # decode the fixtures
    python scripts/fetch_player_sidecar.py --check-analysis # the waveform pipeline
    python scripts/fetch_player_sidecar.py --check-analysis-worker [auto|source|PATH]
                                                            # the engine's analysis worker (C19g)
    python scripts/fetch_player_sidecar.py --check-imports # Windows: every DLL mpv.exe needs
    python scripts/fetch_player_sidecar.py --print-path    # where the binary is
    python scripts/fetch_player_sidecar.py --update-manifest
    python scripts/fetch_player_sidecar.py --update-vulkan-loader  # pin the Vulkan loader
    python scripts/fetch_player_sidecar.py --download-archives DIR  # for the mirror
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = PROJECT_ROOT / "scripts" / "player_sidecar_manifest.json"
DEFAULT_DEST = PROJECT_ROOT / "apps" / "desktop-electron" / "resources" / "player"
DEFAULT_CACHE = PROJECT_ROOT / ".cache" / "player-sidecar"
LICENSE_DIR = PROJECT_ROOT / "third_party" / "mpv"
FIXTURE_DIR = PROJECT_ROOT / "src" / "tests" / "fixtures" / "audio"

#: Options playback drives mpv with (Phase 5).
PLAYBACK_OPTIONS: Tuple[str, ...] = (
    "input-ipc-server",
    "gapless-audio",
    "audio-exclusive",
    "audio-device",
    "idle",
    "terminal",
    "input-terminal",
    "msg-level",
    "msg-color",
    "input-default-bindings",
    "input-media-keys",
    "media-controls",
    "ytdl",
    "load-scripts",
)
#: Options waveform analysis drives mpv with (WAVE-01). A test holds this to the
#: arguments ``cuepoint.data.audio_decode`` actually passes.
ANALYSIS_OPTIONS: Tuple[str, ...] = (
    "ao",
    "ao-pcm-file",
    "ao-pcm-waveheader",
    "af",
    "audio-format",
    "terminal",
    "log-file",
    "load-scripts",
    "ytdl",
    "osc",
    "resume-playback",
    "save-position-on-quit",
    "input-default-bindings",
    "input-terminal",
    "vid",
    "sid",
    "audio-display",
)

#: Written beside the installed binary so ``--verify-only`` can tell a good
#: install from a half-finished or corrupted one without re-downloading.
RECEIPT_NAME = "installed.json"

#: The repository whose releases hold the mpv mirror (DEC-175).
MIRROR_REPO = "stuchain/CuePoint"

#: The Visual C++ 2015-2022 x64 runtime DLLs the Windows mpv imports, shipped
#: next to mpv.exe (lower case: Windows resolves DLL names case-insensitively).
VC_RUNTIME_DLLS: Tuple[str, ...] = (
    "msvcp140.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
)
VC_RUNTIME_ENV = "CUEPOINT_VC_RUNTIME_DIR"
VC_REDIST_COMPONENT = "Microsoft.VisualStudio.Component.VC.Redist.14.Latest"

#: The Khronos Vulkan loader, shipped beside mpv.exe (the manifest's ``vulkan_loader``).
VULKAN_LOADER_DLL = "vulkan-1.dll"
#: Where the LunarG Vulkan Runtime components archive for a version lives.
VULKAN_LOADER_URL = (
    "https://sdk.lunarg.com/sdk/download/{version}/windows/"
    "VulkanRT-{version}-Components.zip"
)
VULKAN_LOADER_ASSET = "VulkanRT-{version}-Components.zip"
#: The mirror release for the loader: its own, so it is mirrored once per loader
#: version and not again for every mpv re-pin.
VULKAN_MIRROR_PREFIX = "sidecar-vulkan"
#: Largest ``vulkan-1.dll`` we accept out of the archive (real ones are under 2 MiB).
VULKAN_LOADER_MAX_BYTES = 16 << 20

#: Windows 10 1903+ system DLLs a shipped binary may import without us bundling
#: them. Everything else mpv.exe imports must sit next to it (the VC runtime and
#: the Vulkan loader are shipped that way). ``api-ms-win-*`` / ``ext-ms-win-*`` API sets are
#: system by prefix (the UCRT ``api-ms-win-crt-*`` among them: built into Win10).
WINDOWS_SYSTEM_DLLS = frozenset(
    {
        "advapi32.dll",
        "avrt.dll",
        "bcrypt.dll",
        "bcryptprimitives.dll",
        "cfgmgr32.dll",
        "combase.dll",
        "comctl32.dll",
        "comdlg32.dll",
        "crypt32.dll",
        "d3d11.dll",
        "d3d9.dll",
        "dwmapi.dll",
        "dwrite.dll",
        "dxgi.dll",
        "dxva2.dll",
        "gdi32.dll",
        "hid.dll",
        "icu.dll",  # Windows 10 1903+
        "imm32.dll",
        "iphlpapi.dll",
        "kernel32.dll",
        "mf.dll",
        "mfplat.dll",
        "mfreadwrite.dll",
        "mmdevapi.dll",
        "msvcrt.dll",
        "ncrypt.dll",
        "normaliz.dll",
        "ntdll.dll",
        "ole32.dll",
        "oleaut32.dll",
        "opengl32.dll",
        "powrprof.dll",
        "propsys.dll",
        "rpcrt4.dll",
        "secur32.dll",
        "setupapi.dll",
        "shcore.dll",
        "shell32.dll",
        "shlwapi.dll",
        "ucrtbase.dll",
        "user32.dll",
        "userenv.dll",
        "uxtheme.dll",
        "version.dll",
        "winmm.dll",
        "wldap32.dll",
        "ws2_32.dll",
        "wtsapi32.dll",
    }
)

DOWNLOAD_TIMEOUT_SECONDS = 300
DOWNLOAD_ATTEMPTS = 3
CHUNK_BYTES = 1 << 20


class PlayerSidecarError(RuntimeError):
    """Any failure that should stop the build with an explanation."""


class AssetRotatedError(PlayerSidecarError):
    """The pinned asset is gone from the release — the pin needs refreshing.

    Distinct from a generic download failure on purpose: the fix is a manifest
    update and a review, not a retry, and saying so saves the reader the
    detective work.
    """


class ChecksumMismatchError(PlayerSidecarError):
    """Downloaded bytes did not hash to the pinned value."""


class SmokeTestError(PlayerSidecarError):
    """The installed binary is not the one the manifest promised."""


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """One pinned artifact for one platform/architecture pair."""

    key: str
    supported: bool
    platform_dir: str
    asset: str = ""
    url: str = ""
    sha256: str = ""
    size: int = 0
    #: ``zip`` (members sit at the archive root) or ``zip+tar.gz`` (the zip
    #: holds a single tarball, which holds the payload — macOS ships this way).
    archive: str = "zip"
    inner_archive: str = ""
    #: Paths inside the archive to install. An explicit list, not everything:
    #: the Windows build ships ``mpv-register.bat``, which registers mpv as a
    #: system media player and has no business inside CuePoint's resources.
    install: Tuple[str, ...] = ()
    #: The executable, relative to the install directory.
    binary: str = ""
    note: str = ""

    @property
    def is_nested(self) -> bool:
        return self.archive == "zip+tar.gz"


@dataclass(frozen=True)
class VulkanLoader:
    """The pinned Khronos Vulkan loader shipped beside the Windows mpv.exe.

    ``sha256`` is empty until the pin has been filled in with
    ``--update-vulkan-loader``; an unpinned loader is never installed.
    """

    version: str
    asset: str
    url: str
    sha256: str = ""
    size: int = 0
    #: The path (or its tail) of the x64 DLL inside the archive.
    member: str = "x64/vulkan-1.dll"
    #: The DLL's own size and SHA-256 (checked on extraction when recorded).
    dll_sha256: str = ""
    dll_size: int = 0
    #: LunarG's licence text for the runtime, shipped beside the other licences.
    runtime_license_member: str = ""
    license_spdx: str = "Apache-2.0"
    license_file: str = "LICENSE.Vulkan-Loader"
    source_url: str = ""
    targets: Tuple[str, ...] = ("win32-x64",)

    @property
    def pinned(self) -> bool:
        return bool(self.sha256)

    @property
    def runtime_license_name(self) -> str:
        """The file name the runtime licence is shipped under, or empty."""
        return self.runtime_license_member.replace("\\", "/").rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Manifest:
    component: str
    version: str
    commit: str
    repo: str
    tag: str
    license_spdx: str
    license_files: Tuple[str, ...]
    source_url: str
    required_decoders: Tuple[str, ...]
    required_options: Tuple[str, ...]
    targets: Dict[str, Target]
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)
    vulkan_loader: Optional[VulkanLoader] = None

    def target(self, key: str) -> Target:
        try:
            return self.targets[key]
        except KeyError:
            known = ", ".join(sorted(self.targets)) or "(none)"
            raise PlayerSidecarError(
                f"No pinned player sidecar for target {key!r}. Pinned targets: {known}."
            ) from None


def _require(mapping: Dict[str, Any], key: str, where: str) -> Any:
    if key not in mapping:
        raise PlayerSidecarError(f"Manifest {where} is missing required key {key!r}")
    return mapping[key]


def _parse_vulkan_loader(raw: Any) -> VulkanLoader:
    if not isinstance(raw, dict):
        raise PlayerSidecarError("Manifest 'vulkan_loader' must be an object")
    sha256 = str(raw.get("sha256", "")).lower()
    if sha256 and not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise PlayerSidecarError(
            f"Manifest vulkan_loader has a malformed sha256: {sha256!r}"
        )
    dll_sha256 = str(raw.get("dll_sha256", "")).lower()
    if dll_sha256 and not re.fullmatch(r"[0-9a-f]{64}", dll_sha256):
        raise PlayerSidecarError(
            f"Manifest vulkan_loader has a malformed dll_sha256: {dll_sha256!r}"
        )
    lic = raw.get("license", {})
    if not isinstance(lic, dict):
        raise PlayerSidecarError("Manifest vulkan_loader 'license' must be an object")
    asset = str(_require(raw, "asset", "vulkan_loader"))
    if "/" in asset or "\\" in asset:
        raise PlayerSidecarError(
            f"Manifest vulkan_loader asset {asset!r} must be a file name"
        )
    return VulkanLoader(
        version=str(_require(raw, "version", "vulkan_loader")),
        asset=asset,
        url=str(_require(raw, "url", "vulkan_loader")),
        sha256=sha256,
        size=int(raw.get("size", 0)),
        member=str(raw.get("member", "x64/vulkan-1.dll")),
        dll_sha256=dll_sha256,
        dll_size=int(raw.get("dll_size", 0)),
        runtime_license_member=str(raw.get("runtime_license_member", "")),
        license_spdx=str(lic.get("spdx", "Apache-2.0")),
        license_file=str(lic.get("file", "LICENSE.Vulkan-Loader")),
        source_url=str(lic.get("source_url", "")),
        targets=tuple(str(t) for t in raw.get("targets", ("win32-x64",))),
    )


def parse_manifest(data: Dict[str, Any]) -> Manifest:
    """Validate and structure a manifest mapping.

    Split from :func:`load_manifest` so the validation rules are testable
    without a file, which is most of what is worth testing here.
    """
    if not isinstance(data, dict):
        raise PlayerSidecarError("Manifest must be a JSON object")

    targets: Dict[str, Target] = {}
    raw_targets = _require(data, "targets", "root")
    if not isinstance(raw_targets, dict) or not raw_targets:
        raise PlayerSidecarError("Manifest 'targets' must be a non-empty object")

    for key, raw in raw_targets.items():
        if not isinstance(raw, dict):
            raise PlayerSidecarError(f"Manifest target {key!r} must be an object")
        supported = bool(raw.get("supported", True))
        platform_dir = _require(raw, "platform_dir", f"target {key!r}")
        if not supported:
            targets[key] = Target(
                key=key,
                supported=False,
                platform_dir=str(platform_dir),
                note=str(raw.get("note", "")),
            )
            continue

        archive = str(raw.get("archive", "zip"))
        if archive not in ("zip", "zip+tar.gz"):
            raise PlayerSidecarError(
                f"Manifest target {key!r} has unsupported archive kind {archive!r}"
            )
        sha256 = str(_require(raw, "sha256", f"target {key!r}")).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise PlayerSidecarError(
                f"Manifest target {key!r} has a malformed sha256: {sha256!r}"
            )
        install = tuple(str(p) for p in raw.get("install", ()))
        if not install:
            raise PlayerSidecarError(f"Manifest target {key!r} installs nothing")
        binary = str(_require(raw, "binary", f"target {key!r}"))
        if not any(
            binary == p or binary.startswith(p.rstrip("/") + "/") for p in install
        ):
            raise PlayerSidecarError(
                f"Manifest target {key!r} names binary {binary!r}, which is not "
                f"covered by its install list {install!r}"
            )
        targets[key] = Target(
            key=key,
            supported=True,
            platform_dir=str(platform_dir),
            asset=str(_require(raw, "asset", f"target {key!r}")),
            url=str(_require(raw, "url", f"target {key!r}")),
            sha256=sha256,
            size=int(raw.get("size", 0)),
            archive=archive,
            inner_archive=str(raw.get("inner_archive", "")),
            install=install,
            binary=binary,
            note=str(raw.get("note", "")),
        )

    lic = _require(data, "license", "root")
    return Manifest(
        component=str(_require(data, "component", "root")),
        version=str(_require(data, "version", "root")),
        commit=str(data.get("commit", "")),
        repo=str(_require(data, "repo", "root")),
        tag=str(_require(data, "tag", "root")),
        license_spdx=str(_require(lic, "spdx", "license")),
        license_files=tuple(str(f) for f in lic.get("files", ())),
        source_url=str(lic.get("source_url", "")),
        required_decoders=tuple(str(d) for d in data.get("required_decoders", ())),
        required_options=tuple(str(o) for o in data.get("required_options", ())),
        targets=targets,
        raw=data,
        vulkan_loader=(
            _parse_vulkan_loader(data["vulkan_loader"])
            if data.get("vulkan_loader")
            else None
        ),
    )


def load_manifest(path: Path = DEFAULT_MANIFEST) -> Manifest:
    if not path.exists():
        raise PlayerSidecarError(f"Manifest not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PlayerSidecarError(f"Manifest is not valid JSON ({path}): {exc}") from exc
    return parse_manifest(data)


# ---------------------------------------------------------------------------
# Target resolution
# ---------------------------------------------------------------------------


def normalize_arch(machine: str) -> str:
    """Map a ``platform.machine()`` value onto the manifest's arch vocabulary."""
    m = machine.lower()
    if m in ("amd64", "x86_64", "x64"):
        return "x64"
    if m in ("arm64", "aarch64"):
        return "arm64"
    return m or "unknown"


def host_target_key(system: Optional[str] = None, machine: Optional[str] = None) -> str:
    """The manifest key for the machine this is running on.

    ``win32``/``darwin``/``linux`` rather than ``Windows``/``Darwin``/``Linux``
    so the vocabulary matches Node's ``process.platform``, which is what the
    Electron side of this contract speaks.
    """
    sys_name = (system or platform.system()).lower()
    plat = {"windows": "win32", "darwin": "darwin", "linux": "linux"}.get(
        sys_name, sys_name
    )
    return f"{plat}-{normalize_arch(machine or platform.machine())}"


def install_dir_for(target: Target, dest_root: Path) -> Path:
    return dest_root / target.platform_dir


def binary_path_for(target: Target, dest_root: Path) -> Path:
    return install_dir_for(target, dest_root) / target.binary


# ---------------------------------------------------------------------------
# Download and verification
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


MPV_REPIN_ADVICE = (
    "mpv publishes binaries only on the rolling `git-release` tag, so "
    "pins expire when CI republishes. Re-pin and review the diff:\n"
    "  python scripts/fetch_player_sidecar.py --update-manifest"
)
VULKAN_REPIN_ADVICE = (
    "The Vulkan loader archive is pinned by SHA-256 in the manifest's "
    "`vulkan_loader`. If LunarG replaced or removed it, re-pin and review the diff:\n"
    "  python scripts/fetch_player_sidecar.py --update-vulkan-loader"
)


def verify_checksum(path: Path, expected: str, *, what: str, advice: str = "") -> None:
    actual = sha256_file(path)
    if actual != expected.lower():
        raise ChecksumMismatchError(
            f"Checksum mismatch for {what}\n"
            f"  file:     {path}\n"
            f"  expected: {expected}\n"
            f"  actual:   {actual}\n"
            "Refusing to install. Delete the cached file and retry; if it keeps "
            "failing, the pinned asset was replaced upstream. "
            + (
                advice
                or "Re-pin with "
                "`python scripts/fetch_player_sidecar.py --update-manifest` and review "
                "the diff before committing it."
            )
        )


def _urlopen(url: str, timeout: int = DOWNLOAD_TIMEOUT_SECONDS):
    request = urllib.request.Request(
        url, headers={"User-Agent": "CuePoint-player-sidecar-fetch"}
    )
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - pinned https


def download(
    url: str,
    dest: Path,
    *,
    expected_sha256: str = "",
    attempts: int = DOWNLOAD_ATTEMPTS,
    quiet: bool = False,
    advice: str = "",
) -> Path:
    """Download ``url`` to ``dest``, retrying transient failures.

    A 404 is not retried: on this release tag it means the pinned asset was
    rotated out, and hammering it changes nothing.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Optional[BaseException] = None
    show_progress = not quiet and sys.stdout.isatty()

    for attempt in range(1, attempts + 1):
        tmp = dest.with_suffix(dest.suffix + f".part{attempt}")
        try:
            with _urlopen(url) as response, tmp.open("wb") as handle:
                total = int(response.headers.get("Content-Length") or 0)
                seen = 0
                while True:
                    chunk = response.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    handle.write(chunk)
                    seen += len(chunk)
                    if show_progress and total:
                        pct = seen * 100 // total
                        print(
                            f"\r  {dest.name}: {pct:3d}% ({seen >> 20}/{total >> 20} MiB)",
                            end="",
                            flush=True,
                        )
            if show_progress:
                print()
            elif not quiet:
                # CI logs are not terminals: one line at the end beats 50
                # carriage-returned ones on a single unreadable line.
                print(f"  downloaded {dest.name} ({seen >> 20} MiB)")
            if expected_sha256:
                verify_checksum(tmp, expected_sha256, what=url, advice=advice)
            tmp.replace(dest)
            return dest
        except urllib.error.HTTPError as exc:
            tmp.unlink(missing_ok=True)
            if exc.code == 404:
                raise AssetRotatedError(
                    f"Pinned asset is no longer published (HTTP 404):\n"
                    f"  {url}\n\n" + (advice or MPV_REPIN_ADVICE)
                ) from exc
            last_error = exc
        except ChecksumMismatchError:
            tmp.unlink(missing_ok=True)
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            tmp.unlink(missing_ok=True)
            last_error = exc
        if attempt < attempts and not quiet:
            print(f"  retrying ({attempt}/{attempts - 1} failed): {last_error}")

    raise PlayerSidecarError(f"Failed to download {url}: {last_error}")


def mirror_url(version: str, asset: str, prefix: str = "sidecar-mpv") -> str:
    """Where CuePoint's own copy of a pinned archive lives (DEC-175).

    The mpv archives live on ``sidecar-mpv-<mpv version>``, the Vulkan loader on
    ``sidecar-vulkan-<loader version>``, so a loader is mirrored once and not again
    for every mpv re-pin.
    """
    return (
        f"https://github.com/{MIRROR_REPO}/releases/download/{prefix}-{version}/{asset}"
    )


def _download_pinned(
    target: Target,
    archive: Path,
    *,
    mirror_version: str,
    quiet: bool,
    mirror_prefix: str = "sidecar-mpv",
    advice: str = "",
    mirror_mismatch_falls_back: bool = False,
) -> Path:
    """Fetch ``target``'s archive: the mirror first, then upstream.

    A mirror that is missing (404) or unreachable falls back to upstream. A
    checksum mismatch from either source is final: bytes that do not hash to
    the pin are never worked around by asking someone else. The one exception is
    ``mirror_mismatch_falls_back`` (the Vulkan loader): a stale mirror copy of a
    re-pinned loader is dropped and upstream, which is checked just as hard, is asked.
    """
    if mirror_version:
        url = mirror_url(mirror_version, target.asset, mirror_prefix)
        try:
            return download(
                url,
                archive,
                expected_sha256=target.sha256,
                quiet=quiet,
                advice=advice,
            )
        except ChecksumMismatchError:
            if not mirror_mismatch_falls_back:
                raise
            if not quiet:
                print("  mirror copy does not match the pin; using upstream")
        except PlayerSidecarError as exc:
            if not quiet:
                reason = "not published" if isinstance(exc, AssetRotatedError) else exc
                print(f"  mirror unavailable ({reason}); using upstream")
    return download(
        target.url,
        archive,
        expected_sha256=target.sha256,
        quiet=quiet,
        advice=advice,
    )


def cached_archive(
    target: Target,
    cache_dir: Path,
    *,
    offline: bool,
    quiet: bool = False,
    mirror_version: str = "",
    mirror_prefix: str = "sidecar-mpv",
    advice: str = "",
    mirror_mismatch_falls_back: bool = False,
) -> Path:
    """Return a verified archive for ``target``, downloading only if needed.

    ``mirror_version`` is the manifest's version; with it the CuePoint mirror is
    tried before the pinned upstream URL (DIST-04).
    """
    archive = cache_dir / target.asset
    if archive.exists():
        try:
            verify_checksum(archive, target.sha256, what=target.asset)
            if not quiet:
                print(f"  cached: {archive.name}")
            return archive
        except ChecksumMismatchError:
            if offline:
                raise
            if not quiet:
                print(f"  cached copy of {archive.name} is corrupt; re-downloading")
            archive.unlink(missing_ok=True)

    if offline:
        raise PlayerSidecarError(
            f"--offline was given but {target.asset} is not in the cache ({cache_dir})"
        )
    if not quiet:
        print(f"  downloading {target.asset} ({target.size >> 20} MiB)")
    return _download_pinned(
        target,
        archive,
        mirror_version=mirror_version,
        quiet=quiet,
        mirror_prefix=mirror_prefix,
        advice=advice,
        mirror_mismatch_falls_back=mirror_mismatch_falls_back,
    )


# ---------------------------------------------------------------------------
# Extraction and installation
# ---------------------------------------------------------------------------


def _safe_members(names: Iterable[str]) -> None:
    """Reject archive paths that would escape the destination directory."""
    for name in names:
        pure = Path(name)
        if pure.is_absolute() or ".." in pure.parts or name.startswith(("/", "\\")):
            raise PlayerSidecarError(f"Refusing to extract unsafe archive path: {name}")


def _wanted(name: str, install: Sequence[str]) -> bool:
    """True when an archive entry is one of the paths we install.

    An entry matches either exactly, or as a descendant of a directory in the
    install list — ``mpv.app`` selects the whole bundle.
    """
    normalized = name.replace("\\", "/").rstrip("/")
    for wanted in install:
        w = wanted.replace("\\", "/").rstrip("/")
        if normalized == w or normalized.startswith(w + "/"):
            return True
    return False


def extract_target(archive: Path, target: Target, install_dir: Path) -> List[Path]:
    """Extract the target's install list from ``archive`` into ``install_dir``.

    Returns the files written, in sorted order, so a receipt can record them.
    """
    if install_dir.exists():
        shutil.rmtree(install_dir)
    install_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive) as zf:
        _safe_members(zf.namelist())
        if target.is_nested:
            inner_name = target.inner_archive or _sole_entry(zf.namelist())
            payload = zf.read(inner_name)
            _extract_tar(payload, target, install_dir)
        else:
            for name in zf.namelist():
                if name.endswith("/") or not _wanted(name, target.install):
                    continue
                out = install_dir / name
                out.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst)

    written = sorted(p for p in install_dir.rglob("*") if p.is_file())
    if not written:
        raise PlayerSidecarError(
            f"Nothing was extracted for {target.key}; the archive layout has "
            f"changed. Expected entries matching {target.install!r} in {archive.name}."
        )
    written = _strip_bundle_detritus(install_dir, written)
    _make_executable(target, install_dir)
    return written


def _sole_entry(names: Sequence[str]) -> str:
    files = [n for n in names if not n.endswith("/")]
    if len(files) != 1:
        raise PlayerSidecarError(
            f"Expected exactly one entry in the outer archive, found {len(files)}"
        )
    return files[0]


def _extract_tar(payload: bytes, target: Target, install_dir: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as tf:
        members = [m for m in tf.getmembers() if _wanted(m.name, target.install)]
        _safe_members(m.name for m in members)
        for member in members:
            if member.issym() or member.islnk():
                raise PlayerSidecarError(
                    f"Refusing to extract link entry {member.name!r}; the upstream "
                    "archive layout has changed and needs review."
                )
        try:
            tf.extractall(install_dir, members=members, filter="data")
        except TypeError:  # Python < 3.11.4 has no extraction filters
            tf.extractall(install_dir, members=members)  # noqa: S202 - members vetted


#: Files that make a macOS bundle unsignable.
#:
#: ``._name`` is an AppleDouble companion holding a resource fork, and upstream
#: mpv's macOS archive ships two of them (``._.gitkeep``, beside the placeholder
#: files in ``Contents/MacOS`` and ``Contents/MacOS/lib``). ``codesign`` refuses
#: any bundle containing one:
#:
#:     mpv.app: code object is not signed at all
#:     In subcomponent: .../Contents/MacOS/._.gitkeep
#:
#: which makes the whole CuePoint app unnotarizable, since nested code has to be
#: signed for the outer signature to be accepted. It fails at *signing* time on
#: a release machine rather than here, so it is stripped at install time where
#: the evidence is still in front of whoever is looking.
#:
#: ``.gitkeep`` is the same problem from the other direction. Upstream ships two
#: empty ones (the AppleDouble files above are their companions), and everything
#: inside ``Contents/MacOS`` is treated as code, so a zero-byte placeholder there
#: draws the identical "code object is not signed at all". They hold no bytes and
#: exist only to keep a directory in someone else's git tree.
_DETRITUS_PREFIXES = ("._",)
_DETRITUS_NAMES = (".DS_Store", ".gitkeep")


def _strip_bundle_detritus(install_dir: Path, written: List[Path]) -> List[Path]:
    """Remove AppleDouble and Finder metadata from an extracted bundle."""
    removed = set()
    for path in list(install_dir.rglob("*")):
        if not path.is_file():
            continue
        name = path.name
        if name.startswith(_DETRITUS_PREFIXES) or name in _DETRITUS_NAMES:
            path.unlink()
            removed.add(path)
    return [p for p in written if p not in removed]


def _make_executable(target: Target, install_dir: Path) -> None:
    """Give the binary (and any bundled libraries) the exec bit on POSIX.

    ``zipfile`` drops permissions entirely, and the ``data`` tar filter trims
    group/other bits. A packaged macOS app is run by users who are not the one
    who built it, so 0o755 is restored explicitly rather than hoped for.
    """
    if os.name == "nt":
        return
    binary = install_dir / target.binary
    if binary.exists():
        binary.chmod(
            binary.stat().st_mode
            | stat.S_IRWXU
            | stat.S_IXGRP
            | stat.S_IXOTH
            | stat.S_IRGRP
            | stat.S_IROTH
        )
    for path in install_dir.rglob("*"):
        if path.is_file() and path.suffix in (".dylib", ".so"):
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def write_receipt(
    manifest: Manifest,
    target: Target,
    install_dir: Path,
    files: Sequence[Path],
    vc_runtime: Sequence[Dict[str, Any]] = (),
    vulkan_loader: Optional[Dict[str, Any]] = None,
) -> Path:
    receipt = {
        "component": manifest.component,
        "version": manifest.version,
        "commit": manifest.commit,
        "target": target.key,
        "asset": target.asset,
        "asset_sha256": target.sha256,
        "binary": target.binary,
        "license_spdx": manifest.license_spdx,
        "files": [
            {
                "path": p.relative_to(install_dir).as_posix(),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
            }
            for p in files
            if p.name != RECEIPT_NAME
        ],
    }
    if vc_runtime:
        receipt["vc_runtime"] = list(vc_runtime)
    if vulkan_loader:
        receipt["vulkan_loader"] = dict(vulkan_loader)
    path = install_dir / RECEIPT_NAME
    path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return path


def verify_install(
    target: Target,
    dest_root: Path,
    *,
    match_manifest: bool = False,
    loader: Optional[VulkanLoader] = None,
) -> Dict[str, Any]:
    """Re-check an installed target against its receipt.

    Catches the failure mode a plain existence check misses: a truncated or
    partially-copied install that has all the right filenames.

    ``match_manifest`` adds the question the receipt alone cannot answer: is
    this the build the manifest *pins*? An install left over from before a
    re-pin is perfectly intact and completely wrong, and it passes every check
    above. That matters twice over — the packaged app would ship a different
    binary from the one the manifest, the NOTICE and the licence audit all
    name. The install path leaves this off on purpose: there a mismatch means
    "reinstall", not "fail".
    """
    install_dir = install_dir_for(target, dest_root)
    receipt_path = install_dir / RECEIPT_NAME
    if not receipt_path.exists():
        raise PlayerSidecarError(
            f"No install receipt at {receipt_path}. Run the fetch script first."
        )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    problems: List[str] = []
    for entry in receipt.get("files", []):
        path = install_dir / entry["path"]
        if not path.exists():
            problems.append(f"missing: {entry['path']}")
            continue
        if path.stat().st_size != entry["size"]:
            problems.append(f"wrong size: {entry['path']}")
            continue
        if sha256_file(path) != entry["sha256"]:
            problems.append(f"content changed: {entry['path']}")
    if problems:
        raise PlayerSidecarError(
            f"Player sidecar install at {install_dir} is damaged:\n  "
            + "\n  ".join(problems)
            + "\nRe-run the fetch script with --force."
        )
    if match_manifest and receipt.get("asset_sha256") != target.sha256:
        raise PlayerSidecarError(
            f"Player sidecar at {install_dir} is {receipt.get('version')} "
            f"({receipt.get('asset')}), but the manifest pins {target.asset}. "
            "Run `python scripts/fetch_player_sidecar.py` to install the pinned build."
        )
    if (
        match_manifest
        and loader is not None
        and loader.pinned
        and not _receipt_has_vulkan(receipt, loader)
    ):
        recorded = receipt.get("vulkan_loader") or {}
        raise PlayerSidecarError(
            f"Player sidecar at {install_dir} ships Vulkan loader "
            f"{recorded.get('version', 'none')}, but the manifest pins "
            f"{loader.version}. Run `python scripts/fetch_player_sidecar.py` to "
            "install the pinned build."
        )
    return receipt


# ---------------------------------------------------------------------------
# Smoke tests — is this the binary the manifest promised, and can it decode?
# ---------------------------------------------------------------------------


def _run(binary: Path, args: Sequence[str], timeout: int = 60) -> str:
    try:
        proc = subprocess.run(
            [str(binary), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except OSError as exc:
        raise SmokeTestError(f"Could not execute {binary}: {exc}") from exc
    return (proc.stdout or "") + (proc.stderr or "")


def smoke_test(manifest: Manifest, binary: Path, *, quiet: bool = False) -> None:
    """Assert the installed binary is the pinned version and has what we need.

    Three separate questions, because they fail for different reasons and a
    single "it ran" check would pass while the app is unable to play a FLAC or
    open an IPC socket:

    1. Is it the version the manifest pinned?
    2. Does it carry every decoder DEC-005 promised?
    3. Does it expose every option CuePoint drives it with, for playback
       (Phase 5) and for waveform analysis (WAVE-01)?
    """
    if not binary.exists():
        raise SmokeTestError(f"Player binary not found: {binary}")

    version_output = _run(binary, ["--version"])
    if manifest.version not in version_output:
        raise SmokeTestError(
            f"Installed mpv is not the pinned build.\n"
            f"  expected version: {manifest.version}\n"
            f"  reported: {version_output.splitlines()[0] if version_output else '(no output)'}"
        )

    decoders = _run(binary, ["--ad=help"])
    missing = [d for d in manifest.required_decoders if not _lists_decoder(decoders, d)]
    if missing:
        raise SmokeTestError(
            "Installed mpv is missing decoders CuePoint depends on (DEC-005): "
            + ", ".join(missing)
        )

    options = _run(binary, ["--list-options"])
    missing_opts = [o for o in manifest.required_options if f"--{o}" not in options]
    if missing_opts:
        raise SmokeTestError(
            "Installed mpv is missing options CuePoint drives it with: "
            + ", ".join(f"--{o}" for o in missing_opts)
        )

    if not quiet:
        print(
            f"  smoke: {manifest.version}, {len(manifest.required_decoders)} decoders, "
            f"{len(manifest.required_options)} options OK"
        )


def _lists_decoder(help_output: str, name: str) -> bool:
    """True if ``name`` appears as a decoder id in ``--ad=help`` output.

    Matched on the id at the start of the entry rather than anywhere in the
    line, so ``flac`` is not satisfied by a description mentioning FLAC.
    """
    pattern = re.compile(rf"^\s*{re.escape(name)}(\s|\s*\(|$)", re.MULTILINE)
    return bool(pattern.search(help_output))


#: Fixture -> (label, carries a tone). The five formats PLAYER-01's acceptance
#: names. Four hold a 441 Hz tone, so decoding them can be checked for actual
#: signal; the MP3 is constructed silence because no encoder ships in the
#: binary we bundle (see scripts/make_audio_fixtures.py), so only its frame
#: count is meaningful.
FORMAT_FIXTURES: Tuple[Tuple[str, str, bool], ...] = (
    ("tone.wav", "WAV / PCM", True),
    ("tone.flac", "FLAC", True),
    ("tone.aiff", "AIFF / PCM big-endian", True),
    ("tone.m4a", "ALAC", True),
    ("tone.mp3", "MP3", False),
)

#: A decoded tone should sit near this amplitude (the fixtures are written at
#: ~0.61 full scale). Generous lower bound: the point is to separate real audio
#: from a stream of zeros, not to measure the encoder.
MIN_TONE_RMS = 1000.0


def check_formats(
    binary: Path, fixture_dir: Path = FIXTURE_DIR, *, quiet: bool = False
) -> List[str]:
    """Decode each format fixture and assert real audio came out.

    Not an exit-code check: mpv is asked to decode the fixture *to a WAV* and
    the result is inspected, so a build that "succeeds" while producing silence
    or nothing at all fails here. This is the packaging-integration half of the
    format spike the roadmap has carried since Round 1 — with libmpv chosen, the
    question is whether the artifact we ship can decode these, not whether the
    codec exists at all.
    """
    import wave

    if not fixture_dir.exists():
        raise SmokeTestError(f"Audio fixtures not found: {fixture_dir}")

    checked: List[str] = []
    with tempfile.TemporaryDirectory(prefix="cuepoint-fmt-") as tmp:
        for name, label, tonal in FORMAT_FIXTURES:
            source = fixture_dir / name
            if not source.exists():
                raise SmokeTestError(f"Missing format fixture: {source}")
            out = Path(tmp) / f"{source.stem}-{source.suffix.lstrip('.')}.wav"
            output = _run(
                binary,
                [
                    "--no-config",
                    "--really-quiet",
                    "--vo=null",
                    f"--o={out}",
                    "--oac=pcm_s16le",
                    "--of=wav",
                    str(source),
                ],
                timeout=120,
            )
            if not out.exists() or out.stat().st_size == 0:
                raise SmokeTestError(
                    f"{label} ({name}) produced no decoded output.\n{output.strip()}"
                )
            with wave.open(str(out), "rb") as wav:
                frames = wav.getnframes()
                rate = wav.getframerate()
                width = wav.getsampwidth()
                pcm = wav.readframes(frames)
            if frames == 0 or rate == 0:
                raise SmokeTestError(f"{label} ({name}) decoded to an empty stream")
            duration = frames / rate
            if duration < 0.05:
                raise SmokeTestError(
                    f"{label} ({name}) decoded only {duration:.3f}s - expected the "
                    "fixture's full length"
                )
            rms = _rms_16bit(pcm) if width == 2 else float("nan")
            if tonal and not (rms >= MIN_TONE_RMS):
                raise SmokeTestError(
                    f"{label} ({name}) decoded {duration:.2f}s of near-silence "
                    f"(RMS {rms:.0f}); the fixture holds a 441 Hz tone, so the "
                    "decoder produced the wrong samples"
                )
            checked.append(f"{label}: {duration:.2f}s @ {rate} Hz, RMS {rms:.0f}")
            if not quiet:
                print(
                    f"  decode {label:24s} {duration:.2f}s @ {rate} Hz  RMS {rms:.0f}"
                )
    return checked


#: The analysis fixture: 60 Hz, 1 kHz and 6 kHz, two seconds each, one tone
#: inside each band after the full one (scripts/make_audio_fixtures.py).
ANALYSIS_FIXTURE = "bands.flac"
#: Which band each of its sections belongs to, in order.
ANALYSIS_SECTIONS: Tuple[str, ...] = ("low", "mid", "high")
#: How far a section's own band must stand above the other two, in decibels.
MIN_BAND_SEPARATION_DB = 12.0
#: Envelope samples left out at each edge of a section, where filters settle.
SECTION_MARGIN_SAMPLES = 15
#: How long each of the fixture's sections lasts, in seconds.
SECTION_SECONDS = 2.0
#: How far a section's edge may sit from where the fixture puts it, in detail
#: columns (T4): one column is 13 ms at 75 a second. The overview hides any
#: decoder delay; a beat grid laid over the detail would show it.
MAX_DETAIL_EDGE_COLUMNS = 1.0
#: Where a band's edge is, as a share of the band's own peak amplitude.
DETAIL_EDGE_LEVEL = 0.5


def _load_audio_decode() -> Any:
    """``cuepoint.data.audio_decode``, loaded from its file.

    Loaded by path rather than imported, so the check does not run
    ``cuepoint.data``'s own imports, which this script has no business
    depending on. The module needs only the standard library and
    ``cuepoint.utils.long_path``, so the repository's ``src`` is on the path
    while it loads (a release check runs from a plain interpreter, where
    ``cuepoint`` is not installed); ``cuepoint/__init__.py`` and
    ``cuepoint/utils/__init__.py`` import nothing heavy.
    """
    import importlib.util

    source_root = PROJECT_ROOT / "src"
    path = source_root / "cuepoint" / "data" / "audio_decode.py"
    spec = importlib.util.spec_from_file_location("cuepoint_audio_decode", path)
    if spec is None or spec.loader is None:
        raise SmokeTestError(f"Could not load the decoder module: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    added = str(source_root) not in sys.path
    if added:
        sys.path.insert(0, str(source_root))
    try:
        spec.loader.exec_module(module)
    finally:
        if added:
            try:
                sys.path.remove(str(source_root))
            except ValueError:
                pass
    return module


def flac_duration_seconds(path: Path) -> float:
    """A FLAC file's length, from its STREAMINFO block.

    Read by hand, because the check must not depend on a tag library: after
    the ``fLaC`` marker and a four-byte block header, STREAMINFO holds the
    sample rate in 20 bits and the total sample count in 36.
    """
    data = path.read_bytes()[:42]
    if len(data) < 42 or data[:4] != b"fLaC" or (data[4] & 0x7F) != 0:
        raise SmokeTestError(f"{path.name} does not start with a STREAMINFO block")
    info = int.from_bytes(data[18:26], "big")
    rate = info >> 44
    total = info & ((1 << 36) - 1)
    if rate == 0 or total == 0:
        raise SmokeTestError(f"{path.name} declares no length")
    return total / rate


def _db(value: float, reference: float) -> float:
    """``value`` over ``reference`` in decibels; silence counts as far below."""
    import math

    if reference <= 0.0:
        return math.inf
    if value <= 0.0:
        return -math.inf
    return 20.0 * math.log10(value / reference)


#: EBU Tech 3341's first case (WAVE-08): a 1 kHz sine, the same in both
#: channels, at this level for this long, reads this many LUFS integrated.
EBU_3341_LEVEL_DBFS = -23.0
EBU_3341_SECONDS = 20
EBU_3341_RATE_HZ = 48_000
EBU_3341_FREQUENCY_HZ = 1_000
#: How far a reading may be from it: the case's own tolerance.
EBU_3341_TOLERANCE = 0.1


def write_ebu_3341_case(path: Path) -> None:
    """Write EBU Tech 3341's first case as 24-bit stereo WAV.

    Generated rather than shipped: 20 seconds of it is 5.8 MB. At 48 kHz a
    1 kHz period is 48 samples, so one sample in each lands on the crest, and
    the sample peak is the level exactly.
    """
    import math
    import struct
    import wave

    amplitude = 10 ** (EBU_3341_LEVEL_DBFS / 20) * (2**23 - 1)
    period = [
        round(
            amplitude
            * math.sin(2 * math.pi * EBU_3341_FREQUENCY_HZ * i / EBU_3341_RATE_HZ)
        )
        for i in range(EBU_3341_RATE_HZ // EBU_3341_FREQUENCY_HZ)
    ]
    frame = b"".join(struct.pack("<i", value)[:3] * 2 for value in period)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(3)
        out.setframerate(EBU_3341_RATE_HZ)
        out.writeframes(frame * (EBU_3341_SECONDS * EBU_3341_FREQUENCY_HZ))


def check_loudness(binary: Path, *, quiet: bool = False) -> str:
    """Hold the loudness meter to EBU Tech 3341's first case (WAVE-08).

    The integrated loudness and the sample peak both read the level, within the
    case's tolerance. A build whose meter is missing, or whose summary reads
    differently, measures nothing here, and fails before it ships.
    """
    import tempfile

    decode = _load_audio_decode()
    with tempfile.TemporaryDirectory(prefix="cuepoint-ebu-3341-") as folder:
        case = Path(folder) / "ebu-3341-case-1.wav"
        write_ebu_3341_case(case)
        try:
            envelope = decode.decode_envelope(case.resolve(), binary)
        except decode.DecodeError as exc:
            raise SmokeTestError(
                f"The analysis pipeline failed on EBU Tech 3341's first case: {exc}"
            ) from exc
    reading = envelope.loudness
    for name, value in (
        ("integrated loudness", reading.integrated_lufs),
        ("sample peak", reading.peak_dbfs),
    ):
        # Rounded: the meter reports tenths, and -23.1 - -23.0 is 0.1000000001.
        off = None if value is None else round(abs(value - EBU_3341_LEVEL_DBFS), 6)
        if off is None or off > EBU_3341_TOLERANCE:
            raise SmokeTestError(
                f"EBU Tech 3341's first case should read {EBU_3341_LEVEL_DBFS} for "
                f"its {name}, within {EBU_3341_TOLERANCE}; the meter read {reading}. "
                "The loudness is not measured, or not read, on this build."
            )
    line = (
        f"loudness: EBU Tech 3341 case 1 reads {reading.integrated_lufs} LUFS, "
        f"peak {reading.peak_dbfs} dBFS"
    )
    if not quiet:
        print(f"  {line}")
    return line


def _load_waveform_detail() -> Any:
    """``cuepoint.core.waveform_detail``, imported with ``src`` on the path.

    It needs nothing but the standard library and ``core/waveform.py``, whose
    package imports run nothing else.
    """
    src = str(PROJECT_ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    import importlib

    return importlib.import_module("cuepoint.core.waveform_detail")


def _detail_edge(levels: bytes, rising: bool, expected: int, window: int) -> float:
    """Where a band's step is, in columns: its first column past half its peak.

    A rising step is the first column at or above the threshold, a falling one
    the first below it, searched within ``window`` columns of ``expected``.
    ``nan`` when there is none.
    """
    if max(levels, default=0) == 0:
        return float("nan")
    threshold = max(levels) * math.sqrt(DETAIL_EDGE_LEVEL)
    for column in range(max(0, expected - window), min(len(levels), expected + window)):
        if (levels[column] >= threshold) == rising:
            return float(column)
    return float("nan")


def check_detail_alignment(
    decode: Any, envelope: Any, transport: str, fixture_name: str
) -> str:
    """The zoomed waveform's steps fall where the fixture puts them (T4).

    Reduces the envelope to detail and finds each band's step: the low band
    ends at 2.000 s, the mid starts there and ends at 4.000 s, the high starts
    there. Each must be within :data:`MAX_DETAIL_EDGE_COLUMNS` of its place. A
    decoder delay would put the beat grid drawn over the detail off the audio.
    """
    detail_module = _load_waveform_detail()
    detail = detail_module.reduce_detail(
        [envelope.full, envelope.low, envelope.mid, envelope.high],
        envelope.duration_ms,
        source_rate_hz=decode.ENVELOPE_RATE_HZ,
    )
    rate = detail.rate_hz
    window = int(SECTION_SECONDS / 2 * rate)
    worst = 0.0
    last = len(ANALYSIS_SECTIONS) - 1
    for index, band in enumerate(ANALYSIS_SECTIONS):
        levels = detail.band(band)
        for rising, seconds in (
            (True, index * SECTION_SECONDS),
            (False, (index + 1) * SECTION_SECONDS),
        ):
            if (rising and index == 0) or (not rising and index == last):
                continue  # the file's own start and end, not a step
            expected = round(seconds * rate)
            found = _detail_edge(levels, rising, expected, window)
            offset = found - expected
            if not abs(offset) <= MAX_DETAIL_EDGE_COLUMNS:
                where = "not found" if math.isnan(found) else f"{offset:+.0f} columns"
                raise SmokeTestError(
                    f"{fixture_name} ({transport}): the {band} band's "
                    f"{'start' if rising else 'end'} should fall at {seconds:.3f} s "
                    f"but is {where} ({1000 * offset / rate:+.0f} ms) from it; "
                    f"at most {MAX_DETAIL_EDGE_COLUMNS:g} column is allowed. The "
                    "decoder delays the envelope, and a beat grid over the "
                    "detail would be off."
                )
            worst = max(worst, abs(offset))
    return (
        f"analysis detail ({transport}): {detail.columns} columns at {rate} a "
        f"second, every band's step within {worst:g} column of its place"
    )


def check_analysis(
    binary: Path, fixture_dir: Path = FIXTURE_DIR, *, quiet: bool = False
) -> List[str]:
    """Run the waveform pipeline on the fixtures and assert what it promises.

    On ``bands.flac``, through every transport this platform uses:

    - the envelope's length matches the file's own within one envelope sample,
      so nothing is padded (encode mode pads; the pipeline must not);
    - each section peaks in its own band, ``MIN_BAND_SEPARATION_DB`` above the
      other two, which also proves the channel order.

    And the same envelope, reduced to the zoomed waveform's 75 columns a second
    (T4), must put each band's step within a column of 2.000 s and 4.000 s
    (:func:`check_detail_alignment`).

    Then every format fixture decodes to an envelope, with signal where the
    fixture holds a tone. A decoder that cannot run the filters fails here
    rather than filling a library with wrong waveforms. Last, the loudness
    meter is held to EBU Tech 3341 (:func:`check_loudness`).
    """
    decode = _load_audio_decode()
    fixture = fixture_dir / ANALYSIS_FIXTURE
    if not fixture.exists():
        raise SmokeTestError(f"Missing analysis fixture: {fixture}")
    expected = flac_duration_seconds(fixture) * decode.ENVELOPE_RATE_HZ
    transports = [decode.default_transport()]
    if decode.TRANSPORT_FILE not in transports:
        transports.append(decode.TRANSPORT_FILE)

    checked: List[str] = []
    for transport in transports:
        try:
            envelope = decode.decode_envelope(
                fixture.resolve(), binary, transport=transport
            )
        except decode.DecodeError as exc:
            raise SmokeTestError(
                f"The analysis pipeline failed on {fixture.name} ({transport}): {exc}"
            ) from exc
        if abs(envelope.frames - expected) > 1:
            raise SmokeTestError(
                f"{fixture.name} ({transport}) gave {envelope.frames} envelope "
                f"samples; its own length is {expected:.2f}. The output is padded "
                "or cut short."
            )
        count = envelope.frames
        sections = len(ANALYSIS_SECTIONS)
        worst = float("inf")
        for index, band in enumerate(ANALYSIS_SECTIONS):
            start = index * count // sections + SECTION_MARGIN_SAMPLES
            end = (index + 1) * count // sections - SECTION_MARGIN_SAMPLES
            peaks = {
                name: max(envelope.band(name)[start:end]) for name in ANALYSIS_SECTIONS
            }
            for other in ANALYSIS_SECTIONS:
                if other == band:
                    continue
                separation = _db(peaks[band], peaks[other])
                worst = min(worst, separation)
                if separation < MIN_BAND_SEPARATION_DB:
                    raise SmokeTestError(
                        f"{fixture.name} ({transport}): section {index + 1} should "
                        f"be in the {band} band, but {other} is only "
                        f"{separation:.1f} dB below it. The bands are wrong or "
                        "in the wrong order."
                    )
        line = (
            f"analysis ({transport}): {count} samples for {expected:.2f} expected, "
            f"bands at least {worst:.1f} dB apart"
        )
        checked.append(line)
        if not quiet:
            print(f"  {line}")
        line = check_detail_alignment(decode, envelope, transport, fixture.name)
        checked.append(line)
        if not quiet:
            print(f"  {line}")

    for name, label, tonal in FORMAT_FIXTURES:
        source = (fixture_dir / name).resolve()
        try:
            envelope = decode.decode_envelope(source, binary)
        except decode.DecodeError as exc:
            raise SmokeTestError(
                f"The analysis pipeline failed on {label} ({name}): {exc}"
            ) from exc
        loudest = max(envelope.full) if envelope.frames else 0.0
        if envelope.frames == 0 or (tonal and loudest < 0.05):
            raise SmokeTestError(
                f"{label} ({name}) analysed to {envelope.frames} samples with a "
                f"peak of {loudest:.3f}; the fixture holds a tone"
            )
        line = f"analysis {label}: {envelope.duration_ms} ms, peak {loudest:.3f}"
        checked.append(line)
        if not quiet:
            print(f"  {line}")
    checked.append(check_loudness(binary, quiet=quiet))
    return checked


#: How long the engine's self-test gets: a packaged engine unpacks itself first.
WORKER_CHECK_TIMEOUT_SECONDS = 180


def resolve_engine(spec: str, resources: Optional[Path] = None) -> Any:
    """The engine a worker check runs: a sidecar's path, or a ``python -m`` command.

    ``auto`` is the sidecar ``build_engine_sidecar.py`` leaves for this
    platform (``resources`` is its folder, for tests); a missing one is an
    error, never a skip, because the check exists to run the packaged engine.
    ``source`` runs ``python -m cuepoint.engine`` from this tree. Anything
    else is the path to an engine.

    Raises:
        SmokeTestError: If the engine is not there.
    """
    if spec == "source":
        return [sys.executable, "-m", "cuepoint.engine"]
    if spec != "auto":
        path = Path(spec)
        if not path.is_file():
            raise SmokeTestError(f"No engine at {path}")
        return path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import build_engine_sidecar as build
    finally:
        sys.path.pop(0)
    key = build.platform_dir()
    if key is None:
        raise SmokeTestError(f"No engine sidecar is built for {sys.platform}")
    name = "cuepoint-engine.exe" if sys.platform == "win32" else "cuepoint-engine"
    sidecar = (resources if resources is not None else build.RESOURCES_ROOT) / key
    sidecar = sidecar / name
    if not sidecar.is_file():
        raise SmokeTestError(
            f"No engine sidecar at {sidecar}; build it with "
            "scripts/build_engine_sidecar.py"
        )
    return sidecar


def _compute_in_process(binary: Path, fixture: Path) -> Any:
    """What the engine's own process makes of ``fixture``: the worker's reference."""
    src = str(PROJECT_ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from cuepoint.services.waveform_computer import InProcessComputer

    return InProcessComputer().compute(
        str(fixture.resolve()), binary, overview=True, detail=True
    )


def _sha256_or_none(data: Optional[bytes]) -> Optional[str]:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _selftest_line(stdout: str) -> Dict[str, Any]:
    for line in reversed(stdout.splitlines()):
        if line.strip():
            try:
                parsed = json.loads(line)
            except ValueError:
                break
            if isinstance(parsed, dict):
                return parsed
            break
    raise SmokeTestError(
        f"The engine's self-test did not print its JSON line; it printed: {stdout[-300:]!r}"
    )


def check_analysis_worker(
    binary: Path,
    engine: Any,
    fixture_dir: Path = FIXTURE_DIR,
    *,
    quiet: bool = False,
) -> List[str]:
    """Run the engine's self-test and hold its worker to the in-process bytes (C19g).

    ``<engine> --analysis-selftest <binary> bands.flac`` makes the engine's
    own worker client (what the app uses) compute the fixture. The check then
    computes it in this process from the source and requires of the engine's
    line:

    - the outcome is ready, and ``worker`` is true: a client that fell back to
      the engine's own process proves nothing about the worker;
    - the overview and the detail hash alike, and the duration, loudness and
      decode errors are equal: the worker makes the in-process bytes;
    - when ``frozen``, ``worker_home`` is the engine's own ``home``: a
      PyInstaller one-file child reuses its parent's unpacked folder (no second
      unpack of the engine). A sidecar, not a command, must say it is frozen.

    The engine runs with ``CUEPOINT_HOME`` in a temporary folder: a stale
    sidecar from before ``--analysis-selftest`` would start the whole engine,
    and must not do so against the real library.

    Args:
        binary: The decoder (mpv).
        engine: The engine's sidecar path, or its command as a list (source).

    Raises:
        SmokeTestError: On the first thing the line does not satisfy.
    """
    fixture = fixture_dir / ANALYSIS_FIXTURE
    if not fixture.exists():
        raise SmokeTestError(f"Missing analysis fixture: {fixture}")
    command = [str(engine)] if isinstance(engine, Path) else [str(a) for a in engine]
    env = dict(os.environ)
    if not isinstance(engine, Path):
        # From source: the package is beside this script.
        src = str(PROJECT_ROOT / "src")
        env["PYTHONPATH"] = src + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
    command += ["--analysis-selftest", str(binary), str(fixture)]
    home_dir = tempfile.mkdtemp(prefix="cuepoint-worker-check-")
    env["CUEPOINT_HOME"] = home_dir
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=WORKER_CHECK_TIMEOUT_SECONDS,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SmokeTestError(
            f"The engine's self-test did not end in {WORKER_CHECK_TIMEOUT_SECONDS} s"
        ) from exc
    except OSError as exc:
        raise SmokeTestError(f"Could not run the engine {command[0]}: {exc}") from exc
    finally:
        shutil.rmtree(home_dir, ignore_errors=True)

    try:
        said = _selftest_line(completed.stdout)
    except SmokeTestError as exc:
        raise SmokeTestError(
            f"{exc} (exit {completed.returncode}); its stderr ended: "
            f"{completed.stderr[-300:]!r}"
        ) from None
    where = "frozen" if said.get("frozen") else "source"
    if said.get("outcome") != "ready" or said.get("worker") is not True:
        why = (
            "the client fell back to the engine's own process, so no worker ran"
            if said.get("worker") is not True
            else f"the analysis ended {said.get('outcome')} ({said.get('reason')})"
        )
        raise SmokeTestError(
            f"The analysis worker ({where}) failed: {why}. "
            f"stderr ended: {completed.stderr[-300:]!r}"
        )
    if completed.returncode != 0:
        raise SmokeTestError(
            f"The engine's self-test exited with code {completed.returncode} "
            f"after a ready line; stderr ended: {completed.stderr[-300:]!r}"
        )

    expected = _compute_in_process(binary, fixture)
    loudness = expected.loudness
    reference = {
        "overview": _sha256_or_none(expected.overview),
        "detail": _sha256_or_none(expected.detail),
        "duration": expected.duration_ms,
        "loudness": {
            "integrated_lufs": loudness.integrated_lufs,
            "peak_dbfs": loudness.peak_dbfs,
            "reason": loudness.reason,
        },
        "decode errors": expected.decode_errors,
    }
    got = {
        "overview": said.get("overview_sha256"),
        "detail": said.get("detail_sha256"),
        "duration": said.get("duration_ms"),
        "loudness": said.get("loudness"),
        "decode errors": said.get("decode_errors"),
    }
    for name, value in reference.items():
        if got[name] != value:
            raise SmokeTestError(
                f"The worker's {name} differs from the in-process one ({where}): "
                f"{got[name]!r} against {value!r}"
            )
    if isinstance(engine, Path) and not said.get("frozen"):
        raise SmokeTestError(
            f"{engine} is not a packaged engine: its self-test says it runs from source"
        )
    if said.get("frozen"):
        home, worker_home = said.get("home"), said.get("worker_home")
        if not home or worker_home != home:
            raise SmokeTestError(
                "The packaged worker did not reuse its parent's unpacked folder: "
                f"the engine is in {home!r}, the worker in {worker_home!r}, so the"
                " worker unpacked the engine again"
            )
    seconds = said.get("start_seconds")
    started = f"{seconds:.2f} s" if isinstance(seconds, (int, float)) else "?"
    line = f"analysis worker ({where}): started in {started}, same bytes as in-process"
    if not quiet:
        print(f"  {line}")
    return [line]


# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------


def _rms_16bit(pcm: bytes) -> float:
    """RMS amplitude of signed 16-bit PCM.

    Hand-rolled rather than ``audioop.rms``: that module was removed in Python
    3.13, and this is four lines.
    """
    import array

    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % samples.itemsize)])
    if not samples:
        return 0.0
    return (sum(float(s) * s for s in samples) / len(samples)) ** 0.5


def install_target(
    manifest: Manifest,
    target: Target,
    *,
    dest_root: Path = DEFAULT_DEST,
    cache_dir: Path = DEFAULT_CACHE,
    offline: bool = False,
    force: bool = False,
    run_smoke: bool = True,
    quiet: bool = False,
    vc_runtime_dir: Optional[Path] = None,
) -> Path:
    """Fetch, verify, extract and smoke-test one target. Returns the binary."""
    install_dir = install_dir_for(target, dest_root)
    binary = binary_path_for(target, dest_root)
    loader = vulkan_loader_for(manifest, target)

    if not force and (install_dir / RECEIPT_NAME).exists():
        try:
            receipt = verify_install(target, dest_root)
            # An install from before the runtime was bundled is intact and wrong.
            # Only worth a reinstall where a runtime folder can be had: a Windows host,
            # or one named explicitly. Elsewhere the install is for checks only.
            lacks_runtime = (
                _is_windows(target)
                and (
                    _host_is_windows()
                    or vc_runtime_dir is not None
                    or bool(os.environ.get(VC_RUNTIME_ENV))
                )
                and not _receipt_has_runtime(receipt)
            )
            if lacks_runtime and not quiet:
                print("  installed build has no Visual C++ runtime; reinstalling")
            # Likewise an install from before the Vulkan loader was shipped, or from
            # another loader pin. An unpinned loader never counts: there is nothing to
            # reinstall it from, and a working install must not be thrown away for it.
            lacks_vulkan = (
                loader is not None
                and loader.pinned
                and not _receipt_has_vulkan(receipt, loader)
            )
            if lacks_vulkan and not quiet:
                print("  installed build lacks the pinned Vulkan loader; reinstalling")
            if (
                receipt.get("asset_sha256") == target.sha256
                and not lacks_runtime
                and not lacks_vulkan
            ):
                if not quiet:
                    print(f"  up to date: {binary}")
                if run_smoke:
                    smoke_test(manifest, binary, quiet=quiet)
                return binary
            if not quiet:
                print("  installed build differs from the manifest; reinstalling")
        except PlayerSidecarError as exc:
            if not quiet:
                print(
                    f"  existing install rejected ({exc.__class__.__name__}); reinstalling"
                )

    archive = cached_archive(
        target,
        cache_dir,
        offline=offline,
        quiet=quiet,
        mirror_version=manifest.version,
    )
    # Fetched before anything is replaced: a loader that cannot be had must not cost
    # a working install (extract_target removes the old one).
    vulkan_archive = (
        fetch_vulkan_loader_archive(
            loader, cache_dir=cache_dir, offline=offline, quiet=quiet
        )
        if loader is not None
        else None
    )
    files = extract_target(archive, target, install_dir)
    copy_license_files(manifest, install_dir, quiet=quiet, vulkan=loader is not None)
    # Shadowing the GPU driver's own loader with this one is fine: mpv runs with
    # --no-video (mpvClient.ts), so it never opens a Vulkan device. Revisit if video
    # or the Vulkan renderer is ever enabled.
    vulkan = (
        install_vulkan_loader(loader, vulkan_archive, install_dir, quiet=quiet)
        if loader is not None and vulkan_archive is not None
        else None
    )
    runtime: List[Dict[str, Any]] = []
    runtime_dir = (
        resolve_vc_runtime_dir(vc_runtime_dir, quiet=quiet)
        if _is_windows(target)
        else None
    )
    if runtime_dir is not None:
        runtime = install_vc_runtime(runtime_dir, install_dir, quiet=quiet)
        # Packaging host: the install is not good unless mpv.exe can load. Before the
        # receipt, so a failed check leaves no receipt and a rerun installs again.
        check_imports(binary, quiet=quiet)
    files = sorted(p for p in install_dir.rglob("*") if p.is_file())
    write_receipt(manifest, target, install_dir, files, runtime, vulkan)
    if not quiet:
        total = sum(p.stat().st_size for p in files)
        print(f"  installed {len(files)} files ({total >> 20} MiB) -> {install_dir}")
    if run_smoke:
        smoke_test(manifest, binary, quiet=quiet)
    return binary


def copy_license_files(
    manifest: Manifest,
    install_dir: Path,
    *,
    quiet: bool = False,
    vulkan: bool = False,
) -> None:
    """Ship the licence texts next to the binary.

    Required, not decorative: CuePoint distributes an mpv binary, and the
    licence has to travel with it. Missing texts are a hard error so a release
    cannot be built without them.
    """
    missing = [
        name for name in manifest.license_files if not (LICENSE_DIR / name).exists()
    ]
    if missing:
        raise PlayerSidecarError(
            "Licence texts are missing from third_party/mpv/: "
            + ", ".join(missing)
            + "\nRun `python scripts/fetch_player_sidecar.py --update-manifest` to "
            "refresh them from the pinned commit."
        )
    licenses = install_dir / "licenses"
    licenses.mkdir(parents=True, exist_ok=True)
    for name in manifest.license_files:
        shutil.copy2(LICENSE_DIR / name, licenses / name)
    if vulkan and manifest.vulkan_loader is not None:
        name = manifest.vulkan_loader.license_file
        if not (LICENSE_DIR / name).exists():
            raise PlayerSidecarError(
                f"The Vulkan loader licence text is missing: third_party/mpv/{name}"
            )
        shutil.copy2(LICENSE_DIR / name, licenses / name)
    notice = LICENSE_DIR / "NOTICE.md"
    if notice.exists():
        shutil.copy2(notice, licenses / "NOTICE.md")


# ---------------------------------------------------------------------------
# Windows: the Visual C++ runtime, and the check that mpv.exe can load
# ---------------------------------------------------------------------------


def _is_windows(target: Target) -> bool:
    return target.key.startswith("win32")


def _host_is_windows() -> bool:
    return platform.system() == "Windows"


def _receipt_has_runtime(receipt: Dict[str, Any]) -> bool:
    shipped = {entry.get("name") for entry in receipt.get("vc_runtime", [])}
    return all(name in shipped for name in VC_RUNTIME_DLLS)


def _has_runtime(directory: Path) -> bool:
    return directory.is_dir() and all(
        (directory / n).is_file() for n in VC_RUNTIME_DLLS
    )


def find_vc_runtime_dir_with_vswhere() -> Optional[Path]:
    """The newest Visual Studio x64 CRT redist folder, or None (Windows only)."""
    candidates = [
        Path(os.environ.get(var, ""))
        / "Microsoft Visual Studio"
        / "Installer"
        / "vswhere.exe"
        for var in ("ProgramFiles(x86)", "ProgramFiles")
    ]
    vswhere = next((c for c in candidates if c.is_file()), None)
    if vswhere is None:
        return None
    base = [str(vswhere), "-latest", "-products", "*"]
    # The redist component first; a fallback without it if that finds nothing.
    for extra in (["-requires", VC_REDIST_COMPONENT], []):
        try:
            out = subprocess.run(
                base + extra + ["-property", "installationPath"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if not out:
            continue
        found = _newest_crt_dir(Path(out.splitlines()[0].strip()))
        if found is not None:
            return found
    return None


def _numeric_version_key(name: str) -> Tuple[int, ...]:
    """Sort key for a folder named like ``14.38.33135``; non-numeric names sort lowest."""
    parts = name.split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return ()
    return tuple(int(p) for p in parts)


def _newest_crt_dir(install_path: Path) -> Optional[Path]:
    redist = install_path / "VC" / "Redist" / "MSVC"
    if not redist.is_dir():
        return None
    versions = [
        d for d in redist.iterdir() if d.is_dir() and _numeric_version_key(d.name) != ()
    ]
    for version_dir in sorted(
        versions, key=lambda d: _numeric_version_key(d.name), reverse=True
    ):
        for crt in sorted((version_dir / "x64").glob("Microsoft.VC14*.CRT")):
            if _has_runtime(crt):
                return crt
    return None


def resolve_vc_runtime_dir(
    explicit: Optional[Path] = None, *, quiet: bool = False
) -> Optional[Path]:
    """Where to copy the Visual C++ runtime DLLs from.

    An explicit directory (``--vc-runtime-dir`` or ``CUEPOINT_VC_RUNTIME_DIR``)
    wins and must hold all three DLLs. Otherwise a Windows host asks vswhere. If
    nothing is found a Windows host (where packaging happens) fails; any other
    host is only fetching the win32 target for checks, so it warns and returns None.
    """
    chosen = explicit
    if chosen is None and os.environ.get(VC_RUNTIME_ENV):
        chosen = Path(os.environ[VC_RUNTIME_ENV])
    if chosen is not None:
        if not _has_runtime(chosen):
            missing = [n for n in VC_RUNTIME_DLLS if not (chosen / n).is_file()]
            raise PlayerSidecarError(
                f"The Visual C++ runtime folder {chosen} lacks: {', '.join(missing)}."
            )
        return chosen
    if _host_is_windows():
        found = find_vc_runtime_dir_with_vswhere()
        if found is not None:
            return found
        raise PlayerSidecarError(
            "Could not find the Visual C++ x64 runtime DLLs "
            f"({', '.join(VC_RUNTIME_DLLS)}) that the Windows mpv needs. Install "
            "Visual Studio or the Build Tools (C++ workload), or pass "
            "--vc-runtime-dir DIR (or set CUEPOINT_VC_RUNTIME_DIR) to a folder "
            "holding them, such as VC\\Redist\\MSVC\\<version>\\x64\\Microsoft.VC143.CRT."
        )
    if not quiet:
        print(
            "WARNING: no Visual C++ runtime folder given (--vc-runtime-dir / "
            f"{VC_RUNTIME_ENV}); the win32 install has no msvcp140/vcruntime140 DLLs. "
            "Fine for a check on this host, not for packaging; --check-imports fails on it.",
            file=sys.stderr,
        )
    return None


def install_vc_runtime(
    runtime_dir: Path, install_dir: Path, *, quiet: bool = False
) -> List[Dict[str, Any]]:
    """Copy the runtime DLLs next to mpv.exe. Returns their name, size and SHA-256."""
    records: List[Dict[str, Any]] = []
    for name in VC_RUNTIME_DLLS:
        dest = install_dir / name
        shutil.copy2(runtime_dir / name, dest)
        records.append(
            {"name": name, "size": dest.stat().st_size, "sha256": sha256_file(dest)}
        )
    if not quiet:
        print(f"  copied Visual C++ runtime ({len(records)} DLLs) from {runtime_dir}")
    return records


def vulkan_loader_for(manifest: Manifest, target: Target) -> Optional[VulkanLoader]:
    """The loader to ship with ``target``, or None (not a Windows target, or none pinned)."""
    loader = manifest.vulkan_loader
    if loader is None or not _is_windows(target) or target.key not in loader.targets:
        return None
    return loader


def _receipt_has_vulkan(receipt: Dict[str, Any], loader: VulkanLoader) -> bool:
    record = receipt.get("vulkan_loader")
    return (
        isinstance(record, dict)
        and record.get("name") == VULKAN_LOADER_DLL
        and record.get("version") == loader.version
        and bool(loader.sha256)
        and record.get("asset_sha256") == loader.sha256
    )


def _vulkan_archive_target(loader: VulkanLoader) -> Target:
    """The loader's archive as a Target, so it is fetched like the mpv archives."""
    return Target(
        key="vulkan-loader",
        supported=True,
        platform_dir="",
        asset=loader.asset,
        url=loader.url,
        sha256=loader.sha256,
        size=loader.size,
    )


def _read_loader_member(archive: Path, loader: VulkanLoader, member: str) -> bytes:
    """The bytes of the one archive entry that is ``member`` (or ends in ``/member``)."""
    want = member.replace("\\", "/").lower().strip("/")
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            _safe_members(i.filename for i in infos)
            hits = [
                i
                for i in infos
                if (n := i.filename.replace("\\", "/").lower()) == want
                or n.endswith("/" + want)
            ]
            if len(hits) != 1:
                raise PlayerSidecarError(
                    f"{loader.asset} holds {len(hits)} entries matching "
                    f"{member!r}, expected exactly one; the archive layout "
                    "changed, so the manifest's vulkan_loader member needs review."
                )
            if hits[0].file_size > VULKAN_LOADER_MAX_BYTES:
                raise PlayerSidecarError(
                    f"{hits[0].filename} in {loader.asset} is implausibly large"
                )
            return zf.read(hits[0])
    except zipfile.BadZipFile as exc:
        raise PlayerSidecarError(f"{loader.asset} is not a zip archive: {exc}") from exc


def _extract_vulkan_dll(archive: Path, loader: VulkanLoader) -> bytes:
    """The x64 ``vulkan-1.dll`` bytes out of the LunarG components archive."""
    data = _read_loader_member(archive, loader, loader.member)
    # Hold it to what mpv.exe loads: a 64-bit Windows DLL.
    try:
        ok = len(data) >= 0x40 and data[:2] == b"MZ"
        if ok:
            (pe_off,) = struct.unpack_from("<I", data, 0x3C)
            ok = data[pe_off : pe_off + 4] == b"PE\0\0" and (
                struct.unpack_from("<H", data, pe_off + 4)[0] == 0x8664
            )
    except struct.error:
        ok = False
    if not ok:
        raise PlayerSidecarError(
            f"{loader.member} in {loader.asset} is not a 64-bit Windows DLL"
        )
    if loader.dll_sha256 and hashlib.sha256(data).hexdigest() != loader.dll_sha256:
        raise PlayerSidecarError(
            f"{loader.member} in {loader.asset} does not match the pinned DLL "
            f"SHA-256 ({loader.dll_sha256}); the archive and the pin disagree."
        )
    return data


def fetch_vulkan_loader_archive(
    loader: VulkanLoader,
    *,
    cache_dir: Path = DEFAULT_CACHE,
    offline: bool = False,
    quiet: bool = False,
) -> Optional[Path]:
    """The verified loader archive, or None for an unpinned loader (with a warning).

    An unpinned loader (no SHA-256 yet) is never fetched, and never an error: the
    install goes ahead without ``vulkan-1.dll`` (an existing working install is kept
    by the caller) and ``--check-imports`` is what fails on it. The mirror is
    ``sidecar-vulkan-<loader version>``, tried first; its bytes failing the pin fall
    back to upstream.
    """
    if not loader.pinned:
        print(
            f"WARNING: the manifest's vulkan_loader ({loader.version}) has no SHA-256 "
            "pin yet; run `python scripts/fetch_player_sidecar.py "
            "--update-vulkan-loader` and commit the manifest. This install has no "
            "vulkan-1.dll: fine for a check, not for packaging; --check-imports "
            "fails on it.",
            file=sys.stderr,
        )
        return None
    return cached_archive(
        _vulkan_archive_target(loader),
        cache_dir,
        offline=offline,
        quiet=quiet,
        mirror_version=loader.version,
        mirror_prefix=VULKAN_MIRROR_PREFIX,
        advice=VULKAN_REPIN_ADVICE,
        mirror_mismatch_falls_back=True,
    )


def install_vulkan_loader(
    loader: VulkanLoader,
    archive: Path,
    install_dir: Path,
    *,
    quiet: bool = False,
) -> Dict[str, Any]:
    """Put ``vulkan-1.dll`` beside mpv.exe, and LunarG's licence with the others.

    Returns the receipt record.
    """
    data = _extract_vulkan_dll(archive, loader)
    dest = install_dir / VULKAN_LOADER_DLL
    dest.write_bytes(data)
    record: Dict[str, Any] = {
        "name": VULKAN_LOADER_DLL,
        "version": loader.version,
        "size": dest.stat().st_size,
        "sha256": sha256_file(dest),
        "asset": loader.asset,
        "asset_sha256": loader.sha256,
        "license_spdx": loader.license_spdx,
    }
    if loader.runtime_license_member:
        licenses = install_dir / "licenses"
        licenses.mkdir(parents=True, exist_ok=True)
        text = _read_loader_member(archive, loader, loader.runtime_license_member)
        (licenses / loader.runtime_license_name).write_bytes(text)
        record["runtime_license"] = loader.runtime_license_name
    if not quiet:
        print(
            f"  installed Vulkan loader {loader.version} ({dest.stat().st_size} bytes)"
        )
    return record


class PEFormatError(PlayerSidecarError):
    """Bytes that are not a PE32/PE32+ file we can read."""


def _read_pe_imports(data: bytes) -> List[str]:
    """DLL names a PE file imports at load time and via delay-load, in file order.

    Stdlib only: just the import directory (index 1) and the delay-import
    directory (index 13) of a PE32 or PE32+ image.
    """
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise PEFormatError("not a PE file (no MZ header)")
    (pe_off,) = struct.unpack_from("<I", data, 0x3C)
    if data[pe_off : pe_off + 4] != b"PE\0\0":
        raise PEFormatError("not a PE file (no PE signature)")
    coff = pe_off + 4
    (n_sections,) = struct.unpack_from("<H", data, coff + 2)
    (opt_size,) = struct.unpack_from("<H", data, coff + 16)
    opt = coff + 20
    (magic,) = struct.unpack_from("<H", data, opt)
    if magic == 0x20B:
        dirs_off, image_base = opt + 112, struct.unpack_from("<Q", data, opt + 24)[0]
    elif magic == 0x10B:
        dirs_off, image_base = opt + 96, struct.unpack_from("<I", data, opt + 28)[0]
    else:
        raise PEFormatError(f"unknown optional header magic {magic:#x}")
    (n_dirs,) = struct.unpack_from("<I", data, dirs_off - 4)
    sections = []
    sec = opt + opt_size
    for i in range(n_sections):
        vsize, vaddr, rawsize, rawptr = struct.unpack_from(
            "<4I", data, sec + 40 * i + 8
        )
        sections.append((vaddr, max(vsize, rawsize), rawptr))

    def to_offset(rva: int) -> int:
        for vaddr, size, rawptr in sections:
            if vaddr <= rva < vaddr + size:
                off = rawptr + rva - vaddr
                if off >= len(data):
                    raise PEFormatError(f"RVA {rva:#x} maps outside the file")
                return off
        raise PEFormatError(f"RVA {rva:#x} is outside every section")

    def cstring(rva: int) -> str:
        start = to_offset(rva)
        end = data.find(b"\0", start)
        if end < 0:
            raise PEFormatError("unterminated DLL name")
        return data[start:end].decode("ascii", "replace")

    def directory(index: int) -> int:
        if index >= n_dirs:
            return 0
        rva, _size = struct.unpack_from("<II", data, dirs_off + 8 * index)
        return rva

    names: List[str] = []
    rva = directory(1)
    if rva:
        off = to_offset(rva)
        while off + 20 <= len(data):
            fields = struct.unpack_from("<5I", data, off)
            if fields == (0, 0, 0, 0, 0):
                break
            names.append(cstring(fields[3]))
            off += 20
    rva = directory(13)
    if rva:
        off = to_offset(rva)
        while off + 32 <= len(data):
            fields = struct.unpack_from("<8I", data, off)
            if fields == (0,) * 8:
                break
            attributes, name_rva = fields[0], fields[1]
            # Bit 0 set: RVAs. Clear: virtual addresses (very old images).
            names.append(cstring(name_rva if attributes & 1 else name_rva - image_base))
            off += 32
    return names


def read_pe_imports(data: bytes) -> List[str]:
    """DLL names ``data`` imports; any malformed or truncated input is a PEFormatError."""
    try:
        return _read_pe_imports(data)
    except (struct.error, ValueError) as exc:
        raise PEFormatError(f"malformed PE file: {exc}") from exc


def unresolved_imports(imports: Iterable[str], shipped: Iterable[str]) -> List[str]:
    """Imports that are neither shipped beside the binary nor expected on Windows."""
    have = {n.lower() for n in shipped}
    missing: List[str] = []
    for name in imports:
        low = name.lower()
        if (
            low in have
            or low in WINDOWS_SYSTEM_DLLS
            or low.startswith(("api-ms-win-", "ext-ms-win-"))
        ):
            continue
        if low not in {m.lower() for m in missing}:
            missing.append(name)
    return missing


def check_imports(binary: Path, *, quiet: bool = False) -> List[str]:
    """Fail unless every DLL ``binary`` imports ships beside it or is a Windows DLL."""
    if not binary.is_file():
        raise PlayerSidecarError(
            f"No player binary at {binary}. Run the fetch script first."
        )
    imports = read_pe_imports(binary.read_bytes())
    if not imports and binary.suffix.lower() == ".exe":
        raise PEFormatError(
            f"{binary.name} lists no imported DLLs; a real Windows executable always "
            "imports kernel32.dll, so the file is not a usable PE image."
        )
    shipped = [p.name for p in binary.parent.iterdir() if p.is_file()]
    missing = unresolved_imports(imports, shipped)
    if missing:
        raise PlayerSidecarError(
            f"{binary.name} imports DLLs that are neither shipped next to it nor "
            f"expected on Windows 10 1903+: {', '.join(missing)}. It would exit with "
            "0xC0000135 (STATUS_DLL_NOT_FOUND) on a PC without them. Ship them "
            "beside it, or, for a genuine Windows system DLL, add it to "
            "WINDOWS_SYSTEM_DLLS. (vulkan-1.dll is not one: GPU drivers install it, "
            "so the manifest's vulkan_loader ships it.)"
        )
    if not quiet:
        print(
            f"  imports ok: {binary.name} needs {len(imports)} DLLs, all accounted for"
        )
    return imports


# ---------------------------------------------------------------------------
# Manifest update (re-pinning)
# ---------------------------------------------------------------------------

#: Release asset suffix -> manifest target key.
ASSET_TARGETS: Dict[str, str] = {
    "x86_64-pc-windows-msvc": "win32-x64",
    "macos-15-arm": "darwin-arm64",
    "macos-15-intel": "darwin-x64",
}

ASSET_RE = re.compile(
    r"^mpv-(?P<version>v[\d.]+(?:-dev)?-g[0-9a-f]+)-(?P<build>\d+)-(?P<suffix>.+)\.zip$"
)

LICENSE_SOURCES: Dict[str, str] = {
    "LICENSE.GPL": "LICENSE.GPL",
    "LICENSE.LGPL": "LICENSE.LGPL",
    "Copyright": "Copyright",
}


def update_manifest(
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    cache_dir: Path = DEFAULT_CACHE,
    quiet: bool = False,
) -> Dict[str, Any]:
    """Re-pin every target from the current release, and refresh licence texts.

    Downloads each asset to hash it — there is no other honest way to record a
    checksum, and a pin whose checksum was copied from a webpage is not a pin.
    """
    existing = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {}
    )
    repo = existing.get("repo", "mpv-player/mpv")
    tag = existing.get("tag", "git-release")

    api = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    if not quiet:
        print(f"Querying {api}")
    with _urlopen(api) as response:
        release = json.loads(response.read().decode("utf-8"))

    assets = {a["name"]: a for a in release.get("assets", [])}
    versions = set()
    new_targets: Dict[str, Any] = {}

    for name, asset in sorted(assets.items()):
        match = ASSET_RE.match(name)
        if not match:
            continue
        key = ASSET_TARGETS.get(match.group("suffix"))
        if key is None:
            continue
        versions.add(match.group("version"))
        if not quiet:
            print(f"  {key}: {name}")

        # GitHub publishes a SHA-256 per asset. Pinning against *that* rather
        # than against our own download means the manifest records what
        # upstream says it published, and a download corrupted in transit — or
        # a same-size stale file sitting in the cache — cannot become the pin.
        upstream = str(asset.get("digest") or "")
        expected = (
            upstream.split(":", 1)[1].lower() if upstream.startswith("sha256:") else ""
        )

        archive = cache_dir / name
        if archive.exists() and archive.stat().st_size == asset["size"] and expected:
            if sha256_file(archive) == expected:
                if not quiet:
                    print("    (cached, digest verified)")
            else:
                if not quiet:
                    print(
                        "    (cached copy does not match the published digest; re-downloading)"
                    )
                archive.unlink()
        if not archive.exists():
            archive = download(
                asset["browser_download_url"],
                archive,
                expected_sha256=expected,
                quiet=quiet,
            )
        digest = sha256_file(archive)
        if expected and digest != expected:
            raise PlayerSidecarError(
                f"{name} does not match the digest GitHub publishes for it "
                f"(expected {expected}, got {digest})"
            )
        if not expected and not quiet:
            print("    WARNING: no upstream digest published; pinning our own hash")
        previous = existing.get("targets", {}).get(key, {})
        new_targets[key] = {
            # `extraResources.from` is macro-expanded as
            # `resources/player/${os}-${arch}`. ${os} expands to mac/win/linux
            # (a Platform's buildConfigurationKey), NOT to process.platform's
            # darwin/win32, and ${arch} to x64/arm64. These directory names have
            # to match that vocabulary or electron-builder silently leaves the
            # payload out of the package with only a warning. The arch half also
            # keeps the two macOS pins from overwriting each other.
            "platform_dir": previous.get(
                "platform_dir",
                "win-x64" if key.startswith("win32") else f"mac-{key.split('-')[1]}",
            ),
            "asset": name,
            "url": asset["browser_download_url"],
            "sha256": digest,
            "size": asset["size"],
            "archive": previous.get(
                "archive", "zip" if key.startswith("win32") else "zip+tar.gz"
            ),
            "inner_archive": previous.get(
                "inner_archive", "" if key.startswith("win32") else "mpv.tar.gz"
            ),
            "install": previous.get(
                "install", ["mpv.exe"] if key.startswith("win32") else ["mpv.app"]
            ),
            "binary": previous.get(
                "binary",
                "mpv.exe" if key.startswith("win32") else "mpv.app/Contents/MacOS/mpv",
            ),
        }

    missing = set(ASSET_TARGETS.values()) - set(new_targets)
    if missing:
        raise PlayerSidecarError(
            "The release no longer publishes assets for: "
            + ", ".join(sorted(missing))
            + ". The upstream naming or matrix has changed and ASSET_TARGETS needs review."
        )
    if len(versions) != 1:
        raise PlayerSidecarError(
            f"Release assets disagree about the version: {sorted(versions)}"
        )

    version = versions.pop()
    commit_match = re.search(r"-g([0-9a-f]+)$", version)
    commit = commit_match.group(1) if commit_match else ""

    updated = dict(existing)
    updated.update(
        {
            "component": "mpv",
            "repo": repo,
            "tag": tag,
            "version": version,
            "commit": commit,
        }
    )
    updated.setdefault(
        "required_decoders",
        ["flac", "alac", "mp3", "pcm_s16be", "wavpack", "ape", "aac"],
    )
    updated.setdefault(
        "required_options",
        list(dict.fromkeys([*PLAYBACK_OPTIONS, *ANALYSIS_OPTIONS])),
    )
    license_block = dict(existing.get("license", {}))
    license_block.setdefault("spdx", "GPL-2.0-or-later")
    license_block["files"] = sorted(LICENSE_SOURCES)
    license_block["source_url"] = (
        f"https://github.com/{repo}/tree/{commit}"
        if commit
        else f"https://github.com/{repo}"
    )
    updated["license"] = license_block
    for key, value in new_targets.items():
        merged = dict(existing.get("targets", {}).get(key, {}))
        merged.update(value)
        updated.setdefault("targets", {})
        updated["targets"][key] = merged
    updated.setdefault("targets", {})
    updated["targets"].setdefault(
        "linux-x64",
        {
            "supported": False,
            "platform_dir": "linux-x64",
            "note": (
                "No prebuilt Linux binary is pinned. Linux is best-effort for the "
                "desktop app; install mpv from the distribution and point CuePoint "
                "at it with CUEPOINT_MPV_PATH."
            ),
        },
    )

    fetch_license_texts(repo, commit, quiet=quiet)

    manifest_path.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
    parse_manifest(updated)  # fail here rather than at the next build
    if not quiet:
        print(f"Wrote {manifest_path} at {version}")
    return updated


def fetch_license_texts(repo: str, commit: str, *, quiet: bool = False) -> None:
    """Download mpv's licence texts at the pinned commit."""
    LICENSE_DIR.mkdir(parents=True, exist_ok=True)
    ref = commit or "master"
    for name, remote in LICENSE_SOURCES.items():
        url = f"https://raw.githubusercontent.com/{repo}/{ref}/{remote}"
        try:
            with _urlopen(url) as response:
                text = response.read()
        except urllib.error.HTTPError as exc:
            raise PlayerSidecarError(
                f"Could not fetch licence text {remote} at {ref}: {exc}"
            ) from exc
        (LICENSE_DIR / name).write_bytes(text)
        if not quiet:
            print(f"  licence: third_party/mpv/{name} ({len(text)} bytes)")


def _download_loader_zip(url: str, dest: Path, *, quiet: bool) -> Path:
    """Download the loader archive, trying ``?Human=true`` when LunarG answers with HTML.

    LunarG's download URLs sometimes serve a page (not the zip) unless asked the way
    a browser asks. Whatever comes back must be a zip.
    """
    candidates = [url]
    if "?" not in url:
        candidates.append(url + "?Human=true")
    last = ""
    for candidate in candidates:
        dest.unlink(missing_ok=True)
        try:
            got = download(candidate, dest, quiet=quiet, advice=VULKAN_REPIN_ADVICE)
        except PlayerSidecarError as exc:
            last = str(exc)
            continue
        if zipfile.is_zipfile(got):
            return got
        last = f"{candidate} did not return a zip archive"
        got.unlink(missing_ok=True)
    raise PlayerSidecarError(f"Could not download the Vulkan loader: {last}")


def update_vulkan_loader(
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    version: Optional[str] = None,
    url: Optional[str] = None,
    cache_dir: Path = DEFAULT_CACHE,
    quiet: bool = False,
) -> Dict[str, Any]:
    """Pin (or re-pin) the Vulkan loader: download it, hash it, write the manifest.

    With no ``version`` the manifest's current one is used. The archive must be a
    zip holding exactly one x64 ``vulkan-1.dll``. Upstream publishes no digest, so the
    hash recorded is of the bytes downloaded here (and of the DLL inside); review the
    diff, then run the Mirror player sidecar workflow so CI holds its own copy.
    """
    existing = json.loads(manifest_path.read_text(encoding="utf-8"))
    section = dict(existing.get("vulkan_loader") or {})
    version = version or section.get("version")
    if not version:
        raise PlayerSidecarError(
            "No Vulkan loader version: pass --vulkan-loader-version"
        )
    if not re.fullmatch(r"\d+(?:\.\d+){2,3}", version):
        raise PlayerSidecarError(f"Malformed Vulkan loader version: {version!r}")
    if version != section.get("version"):
        section.pop("url", None)  # a new version means a new URL
        for stale in ("dll_sha256", "dll_size"):
            section.pop(stale, None)
    asset = VULKAN_LOADER_ASSET.format(version=version)
    url = url or section.get("url") or VULKAN_LOADER_URL.format(version=version)
    section.update({"version": version, "asset": asset, "url": url})
    section.setdefault("member", "x64/vulkan-1.dll")
    section.setdefault("runtime_license_member", "")
    section.setdefault(
        "license",
        {
            "spdx": "Apache-2.0",
            "file": "LICENSE.Vulkan-Loader",
            "source_url": "https://github.com/KhronosGroup/Vulkan-Loader",
        },
    )
    section.setdefault("targets", ["win32-x64"])
    section.pop("todo", None)
    section.pop("dll_sha256", None)  # re-derived below, not trusted from an old pin

    archive = cache_dir / asset
    if not quiet:
        print(f"Downloading {url}")
    archive = _download_loader_zip(url, archive, quiet=quiet)
    section["sha256"] = sha256_file(archive)
    section["size"] = archive.stat().st_size
    loader = _parse_vulkan_loader(section)
    dll = _extract_vulkan_dll(archive, loader)  # fail here, not at the next build
    if loader.runtime_license_member:
        _read_loader_member(archive, loader, loader.runtime_license_member)
    section["dll_sha256"] = hashlib.sha256(dll).hexdigest()
    section["dll_size"] = len(dll)
    if not quiet:
        print(f"  {loader.member}: {len(dll)} bytes; archive sha256 {loader.sha256}")

    existing["vulkan_loader"] = section
    parse_manifest(existing)
    manifest_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    if not quiet:
        print(f"Wrote {manifest_path}")
    return existing


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch and verify the bundled mpv player sidecar (PLAYER-01)"
    )
    parser.add_argument(
        "--target",
        default="host",
        help="Manifest target key, 'host' (default) or 'all'",
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--offline", action="store_true", help="Use the cache only")
    parser.add_argument(
        "--force", action="store_true", help="Reinstall even if current"
    )
    parser.add_argument("--verify-only", action="store_true", help="Check an install")
    parser.add_argument(
        "--print-path", action="store_true", help="Print the binary path"
    )
    parser.add_argument(
        "--skip-smoke", action="store_true", help="Do not run the binary"
    )
    parser.add_argument(
        "--check-formats",
        action="store_true",
        help="Decode the audio fixtures with the installed binary",
    )
    parser.add_argument(
        "--check-analysis",
        action="store_true",
        help="Run the waveform analysis pipeline on the fixtures (WAVE-01)",
    )
    parser.add_argument(
        "--check-analysis-worker",
        nargs="?",
        const="auto",
        default=None,
        metavar="ENGINE",
        help="Start the engine's analysis worker and hold it to the in-process "
        "bytes (C19g). ENGINE: 'auto' (default) the built sidecar, 'source' "
        "python -m cuepoint.engine, or a path",
    )
    parser.add_argument(
        "--check-imports",
        action="store_true",
        help="Windows target: fail if mpv.exe imports a DLL that is neither shipped "
        "beside it nor a Windows system DLL (static, runs on any host)",
    )
    parser.add_argument(
        "--vc-runtime-dir",
        type=Path,
        metavar="DIR",
        help="Folder with msvcp140.dll, vcruntime140.dll and vcruntime140_1.dll to ship "
        f"with the Windows mpv (default: ${VC_RUNTIME_ENV}, then vswhere on Windows)",
    )
    parser.add_argument(
        "--update-vulkan-loader",
        action="store_true",
        help="Download the Vulkan loader archive and pin its SHA-256 in the manifest "
        "(the version in the manifest, or --vulkan-loader-version)",
    )
    parser.add_argument(
        "--vulkan-loader-version",
        metavar="VERSION",
        help="With --update-vulkan-loader: the LunarG Vulkan Runtime version, e.g. 1.4.309.0",
    )
    parser.add_argument(
        "--vulkan-loader-url",
        metavar="URL",
        help="With --update-vulkan-loader: download from here instead of sdk.lunarg.com",
    )
    parser.add_argument(
        "--mpv",
        type=Path,
        help="Check this mpv instead of the bundled one (formats and analysis only)",
    )
    parser.add_argument(
        "--update-manifest", action="store_true", help="Re-pin the manifest"
    )
    parser.add_argument(
        "--download-archives",
        type=Path,
        metavar="DIR",
        help="Download and verify every pinned archive from upstream into DIR (the mirror workflow, DIST-04)",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=None,
        metavar="ASSET",
        help="With --download-archives: fetch only this asset (repeatable)",
    )
    parser.add_argument("-q", "--quiet", action="store_true")
    return parser


def download_archives(
    manifest: Manifest,
    out_dir: Path,
    *,
    quiet: bool = False,
    only: Optional[Sequence[str]] = None,
) -> List[Path]:
    """Download every supported target's pinned archive from upstream into ``out_dir``.

    Always upstream, never the mirror: this is what fills the mirror. Each file
    is checked against its pinned SHA-256 before it is kept. The pinned Vulkan
    loader archive comes with them. ``only`` restricts it to the named assets.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    for target in manifest.targets.values():
        if not target.supported or (only is not None and target.asset not in only):
            continue
        if not quiet:
            print(f"{target.key}: {target.asset}")
        written.append(
            download(
                target.url,
                out_dir / target.asset,
                expected_sha256=target.sha256,
                quiet=quiet,
            )
        )
    loader = manifest.vulkan_loader
    loader_error: Optional[PlayerSidecarError] = None
    if loader is not None and (only is None or loader.asset in only):
        if not loader.pinned:
            print(
                f"WARNING: vulkan_loader {loader.version} is not pinned yet "
                "(--update-vulkan-loader); not downloading it.",
                file=sys.stderr,
            )
        else:
            if not quiet:
                print(f"vulkan-loader: {loader.asset}")
            try:
                written.append(
                    download(
                        loader.url,
                        out_dir / loader.asset,
                        expected_sha256=loader.sha256,
                        quiet=quiet,
                        advice=VULKAN_REPIN_ADVICE,
                    )
                )
            except PlayerSidecarError as exc:
                # The mpv archives are already in out_dir: keep them, fail at the end.
                loader_error = exc
    if loader_error is not None:
        raise loader_error
    return written


def _selected_targets(manifest: Manifest, requested: str) -> List[Target]:
    if requested == "all":
        return [t for t in manifest.targets.values() if t.supported]
    key = host_target_key() if requested == "host" else requested
    return [manifest.target(key)]


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.update_manifest:
            update_manifest(args.manifest, cache_dir=args.cache_dir, quiet=args.quiet)
            return 0

        if args.update_vulkan_loader:
            update_vulkan_loader(
                args.manifest,
                version=args.vulkan_loader_version,
                url=args.vulkan_loader_url,
                cache_dir=args.cache_dir,
                quiet=args.quiet,
            )
            return 0

        if args.mpv is not None:
            # A named mpv, as CUEPOINT_MPV_PATH names one: on Linux, which pins
            # none, this is how a contributor checks the pipeline at all.
            if not args.mpv.is_file():
                print(f"No mpv at {args.mpv}", file=sys.stderr)
                return 2
            if args.check_formats:
                check_formats(args.mpv, quiet=args.quiet)
            if args.check_analysis:
                check_analysis(args.mpv, quiet=args.quiet)
            if args.check_analysis_worker:
                check_analysis_worker(
                    args.mpv,
                    resolve_engine(args.check_analysis_worker),
                    quiet=args.quiet,
                )
            return 0

        manifest = load_manifest(args.manifest)
        if args.download_archives is not None:
            download_archives(
                manifest, args.download_archives, quiet=args.quiet, only=args.only
            )
            return 0
        requested = args.target
        if requested == "host":
            key = host_target_key()
            target = manifest.targets.get(key)
            if target is None:
                print(
                    f"No pinned player sidecar for this machine ({key}).\n"
                    f"Pinned targets: {', '.join(sorted(manifest.targets))}.",
                    file=sys.stderr,
                )
                return 2
            if not target.supported:
                # Not a failure: Linux is documented best-effort, and CI runs
                # this job on ubuntu too. Say why and let the build continue.
                print(f"NOTICE: no bundled player sidecar for {key}.")
                if target.note:
                    print(f"        {target.note}")
                return 0

        targets = _selected_targets(manifest, requested)

        if args.print_path:
            for target in targets:
                print(binary_path_for(target, args.dest))
            return 0

        if args.check_imports:
            for target in targets:
                if not _is_windows(target):
                    print(
                        f"  (import check skipped: {target.key} is not a Windows target)"
                    )
                    continue
                check_imports(binary_path_for(target, args.dest), quiet=args.quiet)
            return 0

        if args.verify_only:
            for target in targets:
                receipt = verify_install(
                    target,
                    args.dest,
                    match_manifest=True,
                    loader=vulkan_loader_for(manifest, target),
                )
                print(
                    f"OK {target.key}: {receipt['version']} ({len(receipt['files'])} files)"
                )
            return 0

        host = host_target_key()
        for target in targets:
            if not args.quiet:
                print(f"{manifest.component} {manifest.version} -> {target.key}")
            is_host = target.key == host
            binary = install_target(
                manifest,
                target,
                dest_root=args.dest,
                cache_dir=args.cache_dir,
                offline=args.offline,
                force=args.force,
                run_smoke=is_host and not args.skip_smoke,
                quiet=args.quiet,
                vc_runtime_dir=args.vc_runtime_dir,
            )
            if not is_host and not args.quiet:
                print("  (cross-platform target: installed and verified, not executed)")
            if args.check_formats:
                if not is_host:
                    print("  (format check skipped: not the host platform)")
                else:
                    check_formats(binary, quiet=args.quiet)
            if args.check_analysis:
                if not is_host:
                    print("  (analysis check skipped: not the host platform)")
                else:
                    check_analysis(binary, quiet=args.quiet)
            if args.check_analysis_worker:
                if not is_host:
                    print("  (analysis worker check skipped: not the host platform)")
                else:
                    check_analysis_worker(
                        binary,
                        resolve_engine(args.check_analysis_worker),
                        quiet=args.quiet,
                    )
        return 0

    except PlayerSidecarError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
