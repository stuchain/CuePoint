"""Unit tests for the player sidecar fetcher (PLAYER-01, DEC-049).

None of these touch the network or the real mpv binary. What is worth testing
here is the logic that decides whether an artifact is trustworthy and how it is
laid out on disk — checksum enforcement, archive shapes, path safety, the
receipt, and the error a rotated pin produces. Archives are synthesized in the
tests, so the shapes under test are the ones the manifest actually declares
rather than whatever happened to be downloaded.

The tests that need a real binary live in
`src/tests/integration/test_player_sidecar_binary.py` and skip when it is absent.
"""

from __future__ import annotations

import email.message
import hashlib
import importlib.util
import io
import json
import os
import math
import struct
import subprocess
import sys
import tarfile
import urllib.error
import zipfile
from pathlib import Path
from typing import Dict

import pytest

# src/tests/unit/scripts -> 5 levels up
_REPO_ROOT = Path(__file__).resolve().parents[4]
_SCRIPT = _REPO_ROOT / "scripts" / "fetch_player_sidecar.py"


def _load_script_module():
    """Import fetch_player_sidecar.py as a module (scripts/ is not a package).

    Registered in ``sys.modules`` *before* execution: the module defines
    dataclasses, and ``@dataclass`` resolves annotations through
    ``sys.modules[cls.__module__]``, which does not exist yet during
    ``exec_module``.
    """
    spec = importlib.util.spec_from_file_location("fetch_player_sidecar", _SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fps = _load_script_module()


def _load_sibling(name: str):
    """Import another script of ``scripts/`` by name."""
    spec = importlib.util.spec_from_file_location(
        name, _REPO_ROOT / "scripts" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _no_vc_runtime_lookup(monkeypatch):
    """Tests install win32 targets: keep the host and the environment out of it."""
    monkeypatch.delenv(fps.VC_RUNTIME_ENV, raising=False)
    monkeypatch.setattr(fps, "_host_is_windows", lambda: False)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _flat_zip(path: Path, entries: Dict[str, bytes]) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _nested_zip(
    path: Path, entries: Dict[str, bytes], inner: str = "mpv.tar.gz"
) -> str:
    """A zip holding a single tar.gz, the way macOS builds ship."""
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode="w:gz") as tf:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(inner, tar_buffer.getvalue())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_dict(**overrides) -> dict:
    base = {
        "component": "mpv",
        "repo": "mpv-player/mpv",
        "tag": "git-release",
        "version": "v0.41.0-dev-gabc123",
        "commit": "abc123",
        "required_decoders": ["flac"],
        "required_options": ["input-ipc-server"],
        "license": {
            "spdx": "GPL-2.0-or-later",
            "files": ["LICENSE.GPL"],
            "source_url": "https://github.com/mpv-player/mpv/tree/abc123",
        },
        "targets": {
            "win32-x64": {
                "platform_dir": "win",
                "asset": "mpv.zip",
                "url": "https://example.invalid/mpv.zip",
                "sha256": "0" * 64,
                "size": 10,
                "archive": "zip",
                "install": ["mpv.exe"],
                "binary": "mpv.exe",
            }
        },
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Manifest validation
# ---------------------------------------------------------------------------


class TestManifestValidation:
    def test_parses_a_well_formed_manifest(self):
        manifest = fps.parse_manifest(_manifest_dict())
        assert manifest.component == "mpv"
        assert manifest.target("win32-x64").binary == "mpv.exe"

    def test_rejects_a_malformed_checksum(self):
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = "not-a-hash"
        with pytest.raises(fps.PlayerSidecarError, match="malformed sha256"):
            fps.parse_manifest(data)

    def test_rejects_a_binary_outside_the_install_list(self):
        """A pin that installs one thing and points at another is a typo that
        would otherwise surface as a confusing missing-file error at runtime."""
        data = _manifest_dict()
        data["targets"]["win32-x64"]["binary"] = "somewhere/else.exe"
        with pytest.raises(
            fps.PlayerSidecarError, match="not covered by its install list"
        ):
            fps.parse_manifest(data)

    def test_accepts_a_binary_inside_an_installed_directory(self):
        data = _manifest_dict()
        data["targets"]["win32-x64"].update(
            {"install": ["mpv.app"], "binary": "mpv.app/Contents/MacOS/mpv"}
        )
        assert fps.parse_manifest(data).target("win32-x64").binary.endswith("mpv")

    def test_rejects_an_unknown_archive_kind(self):
        data = _manifest_dict()
        data["targets"]["win32-x64"]["archive"] = "rar"
        with pytest.raises(fps.PlayerSidecarError, match="unsupported archive"):
            fps.parse_manifest(data)

    def test_rejects_a_target_that_installs_nothing(self):
        data = _manifest_dict()
        data["targets"]["win32-x64"]["install"] = []
        with pytest.raises(fps.PlayerSidecarError, match="installs nothing"):
            fps.parse_manifest(data)

    def test_unsupported_targets_need_no_artifact(self):
        """Linux is pinned as unsupported and must not require a checksum."""
        data = _manifest_dict()
        data["targets"]["linux-x64"] = {
            "supported": False,
            "platform_dir": "linux",
            "note": "use the system mpv",
        }
        manifest = fps.parse_manifest(data)
        assert manifest.target("linux-x64").supported is False

    def test_reports_unknown_targets_with_the_known_ones(self):
        manifest = fps.parse_manifest(_manifest_dict())
        with pytest.raises(fps.PlayerSidecarError, match="win32-x64"):
            manifest.target("solaris-sparc")


class TestShippedManifest:
    """The manifest that is actually committed must stay valid and honest."""

    def test_repository_manifest_parses(self):
        manifest = fps.load_manifest()
        assert manifest.component == "mpv"
        assert manifest.targets, "no targets pinned"

    def test_every_supported_target_pins_a_real_checksum(self):
        for target in fps.load_manifest().targets.values():
            if target.supported:
                assert len(target.sha256) == 64
                assert target.sha256 != "0" * 64
                assert target.url.startswith("https://")

    def test_platform_dirs_match_electron_builder_macros(self):
        """`extraResources` uses `${os}-${arch}`.

        ${os} expands to mac/win/linux and ${arch} to x64/arm64 — not to
        process.platform's darwin/win32. Getting this wrong makes
        electron-builder skip the payload with only a warning and produce an app
        with no player in it, which is exactly what the engine sidecar's own
        packaging used to do. `test_packaging_resource_paths.py` now guards both.
        """
        allowed_os = {"mac", "win", "linux"}
        allowed_arch = {"x64", "arm64"}
        for target in fps.load_manifest().targets.values():
            os_part, _, arch_part = target.platform_dir.partition("-")
            assert os_part in allowed_os, (
                f"{target.key} uses platform_dir {target.platform_dir!r}, whose "
                f"os half ${{os}} never expands to"
            )
            assert arch_part in allowed_arch, (
                f"{target.key} uses platform_dir {target.platform_dir!r}, whose "
                f"arch half ${{arch}} never expands to"
            )

    def test_no_two_targets_share_an_install_directory(self):
        """Two macOS pins (arm64 and x64) must not overwrite each other."""
        dirs = [t.platform_dir for t in fps.load_manifest().targets.values()]
        assert len(dirs) == len(set(dirs)), f"colliding install directories: {dirs}"

    def test_required_capabilities_cover_what_phase_5_needs(self):
        manifest = fps.load_manifest()
        # DEC-005 promised these formats; Phase 5 drives these options.
        assert {"flac", "alac", "mp3"} <= set(manifest.required_decoders)
        assert {"input-ipc-server", "gapless-audio", "audio-exclusive"} <= set(
            manifest.required_options
        )


# ---------------------------------------------------------------------------
# Target resolution
# ---------------------------------------------------------------------------


class TestTargetResolution:
    @pytest.mark.parametrize(
        ("machine", "expected"),
        [
            ("AMD64", "x64"),
            ("x86_64", "x64"),
            ("arm64", "arm64"),
            ("aarch64", "arm64"),
        ],
    )
    def test_normalizes_architectures(self, machine, expected):
        assert fps.normalize_arch(machine) == expected

    @pytest.mark.parametrize(
        ("system", "machine", "expected"),
        [
            ("Windows", "AMD64", "win32-x64"),
            ("Darwin", "arm64", "darwin-arm64"),
            ("Darwin", "x86_64", "darwin-x64"),
            ("Linux", "x86_64", "linux-x64"),
        ],
    )
    def test_host_key_uses_node_platform_names(self, system, machine, expected):
        assert fps.host_target_key(system, machine) == expected


# ---------------------------------------------------------------------------
# Checksums
# ---------------------------------------------------------------------------


class TestChecksums:
    def test_accepts_matching_bytes(self, tmp_path):
        path = tmp_path / "a.bin"
        path.write_bytes(b"hello")
        fps.verify_checksum(path, hashlib.sha256(b"hello").hexdigest(), what="a.bin")

    def test_rejects_mismatched_bytes_and_says_how_to_recover(self, tmp_path):
        path = tmp_path / "a.bin"
        path.write_bytes(b"tampered")
        with pytest.raises(fps.ChecksumMismatchError) as excinfo:
            fps.verify_checksum(path, "0" * 64, what="a.bin")
        assert "--update-manifest" in str(excinfo.value)

    def test_is_case_insensitive_about_the_pin(self, tmp_path):
        path = tmp_path / "a.bin"
        path.write_bytes(b"hello")
        fps.verify_checksum(
            path, hashlib.sha256(b"hello").hexdigest().upper(), what="a.bin"
        )


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


class TestExtraction:
    def _target(self, tmp_path, **overrides):
        data = _manifest_dict()
        data["targets"]["win32-x64"].update(overrides)
        return fps.parse_manifest(data).target("win32-x64")

    def test_installs_only_the_listed_entries(self, tmp_path):
        """The Windows archive ships mpv-register.bat, which must not be shipped
        on to users: it registers mpv as a system media handler."""
        archive = tmp_path / "mpv.zip"
        _flat_zip(
            archive,
            {
                "mpv.exe": b"binary",
                "mpv-register.bat": b"do not ship me",
                "vulkan-1.dll": b"lib",
            },
        )
        target = self._target(tmp_path, install=["mpv.exe"], binary="mpv.exe")
        install_dir = tmp_path / "out"

        written = fps.extract_target(archive, target, install_dir)

        assert [p.name for p in written] == ["mpv.exe"]
        assert not (install_dir / "mpv-register.bat").exists()

    def test_extracts_a_nested_tarball_bundle(self, tmp_path):
        """macOS ships a zip containing a tar.gz containing mpv.app."""
        archive = tmp_path / "mpv-mac.zip"
        _nested_zip(
            archive,
            {
                "mpv.app/Contents/MacOS/mpv": b"macho",
                "mpv.app/Contents/MacOS/lib/libx.dylib": b"dylib",
                "mpv.app/Contents/Info.plist": b"<plist/>",
            },
        )
        target = self._target(
            tmp_path,
            archive="zip+tar.gz",
            inner_archive="mpv.tar.gz",
            install=["mpv.app"],
            binary="mpv.app/Contents/MacOS/mpv",
        )
        install_dir = tmp_path / "out"

        fps.extract_target(archive, target, install_dir)

        assert (install_dir / "mpv.app/Contents/MacOS/mpv").read_bytes() == b"macho"
        assert (install_dir / "mpv.app/Contents/MacOS/lib/libx.dylib").exists()

    def test_strips_the_files_that_make_the_bundle_unsignable(self, tmp_path):
        """Upstream's mpv.app carries placeholders that codesign refuses.

        The real archive ships ``.gitkeep`` in ``Contents/MacOS`` and in
        ``Contents/MacOS/lib``, each with an AppleDouble ``._.gitkeep``
        companion. Everything under ``Contents/MacOS`` is treated as code, so
        codesign rejects the whole bundle with "code object is not signed at
        all", the nested signature never happens, and notarization of the
        CuePoint app fails on a release machine rather than here.
        """
        archive = tmp_path / "mpv-mac.zip"
        _nested_zip(
            archive,
            {
                "mpv.app/Contents/MacOS/mpv": b"macho",
                "mpv.app/Contents/MacOS/.gitkeep": b"",
                "mpv.app/Contents/MacOS/._.gitkeep": b"\x00\x05\x16\x07",
                "mpv.app/Contents/MacOS/lib/libx.dylib": b"dylib",
                "mpv.app/Contents/MacOS/lib/.gitkeep": b"",
                "mpv.app/Contents/MacOS/lib/._.gitkeep": b"\x00\x05\x16\x07",
                "mpv.app/Contents/.DS_Store": b"junk",
                "mpv.app/Contents/Info.plist": b"<plist/>",
            },
        )
        target = self._target(
            tmp_path,
            archive="zip+tar.gz",
            inner_archive="mpv.tar.gz",
            install=["mpv.app"],
            binary="mpv.app/Contents/MacOS/mpv",
        )
        install_dir = tmp_path / "out"

        written = fps.extract_target(archive, target, install_dir)

        leftovers = sorted(
            p.relative_to(install_dir).as_posix()
            for p in install_dir.rglob("*")
            if p.is_file()
            and (p.name.startswith("._") or p.name in {".gitkeep", ".DS_Store"})
        )
        assert leftovers == []
        # The payload itself survives, and the return value does not promise
        # files that are no longer on disk.
        assert (install_dir / "mpv.app/Contents/MacOS/mpv").read_bytes() == b"macho"
        assert (install_dir / "mpv.app/Contents/MacOS/lib/libx.dylib").exists()
        assert all(p.exists() for p in written)

    def test_replaces_a_previous_install_rather_than_merging(self, tmp_path):
        archive = tmp_path / "mpv.zip"
        _flat_zip(archive, {"mpv.exe": b"new"})
        target = self._target(tmp_path)
        install_dir = tmp_path / "out"
        install_dir.mkdir()
        (install_dir / "stale.exe").write_bytes(b"from an older pin")

        fps.extract_target(archive, target, install_dir)

        assert not (install_dir / "stale.exe").exists()

    def test_rejects_an_archive_whose_layout_changed(self, tmp_path):
        archive = tmp_path / "mpv.zip"
        _flat_zip(archive, {"somethingelse.exe": b"x"})
        target = self._target(tmp_path)
        with pytest.raises(fps.PlayerSidecarError, match="Nothing was extracted"):
            fps.extract_target(archive, target, tmp_path / "out")

    def test_refuses_path_traversal(self, tmp_path):
        archive = tmp_path / "evil.zip"
        _flat_zip(archive, {"../escaped.exe": b"x", "mpv.exe": b"ok"})
        target = self._target(tmp_path)
        with pytest.raises(fps.PlayerSidecarError, match="unsafe archive path"):
            fps.extract_target(archive, target, tmp_path / "out")

    def test_refuses_links_in_the_bundle(self, tmp_path):
        """Upstream ships no links today; if that changes it needs review, not
        silent extraction."""
        archive = tmp_path / "mpv-mac.zip"
        tar_buffer = io.BytesIO()
        with tarfile.open(fileobj=tar_buffer, mode="w:gz") as tf:
            info = tarfile.TarInfo("mpv.app/Contents/MacOS/mpv")
            info.size = 5
            tf.addfile(info, io.BytesIO(b"macho"))
            link = tarfile.TarInfo("mpv.app/Contents/MacOS/evil")
            link.type = tarfile.SYMTYPE
            link.linkname = "/etc/passwd"
            tf.addfile(link)
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("mpv.tar.gz", tar_buffer.getvalue())

        target = self._target(
            tmp_path,
            archive="zip+tar.gz",
            inner_archive="mpv.tar.gz",
            install=["mpv.app"],
            binary="mpv.app/Contents/MacOS/mpv",
        )
        with pytest.raises(fps.PlayerSidecarError, match="link entry"):
            fps.extract_target(archive, target, tmp_path / "out")


# ---------------------------------------------------------------------------
# Receipt and verification
# ---------------------------------------------------------------------------


class TestReceipt:
    def _install(self, tmp_path):
        archive = tmp_path / "mpv.zip"
        _flat_zip(archive, {"mpv.exe": b"binary-bytes"})
        manifest = fps.parse_manifest(_manifest_dict())
        target = manifest.target("win32-x64")
        install_dir = tmp_path / "player" / "win"
        files = fps.extract_target(archive, target, install_dir)
        fps.write_receipt(manifest, target, install_dir, files)
        return manifest, target, install_dir

    def test_records_what_was_installed(self, tmp_path):
        manifest, target, install_dir = self._install(tmp_path)
        receipt = json.loads((install_dir / "installed.json").read_text())
        assert receipt["version"] == manifest.version
        assert receipt["license_spdx"] == "GPL-2.0-or-later"
        assert [f["path"] for f in receipt["files"]] == ["mpv.exe"]

    def test_verify_passes_for_an_intact_install(self, tmp_path):
        _, target, _ = self._install(tmp_path)
        assert fps.verify_install(target, tmp_path / "player")["target"] == "win32-x64"

    def test_verify_detects_a_truncated_file(self, tmp_path):
        """The failure a mere existence check misses."""
        _, target, install_dir = self._install(tmp_path)
        (install_dir / "mpv.exe").write_bytes(b"trunc")
        with pytest.raises(fps.PlayerSidecarError, match="wrong size"):
            fps.verify_install(target, tmp_path / "player")

    def test_verify_detects_swapped_content_of_the_same_size(self, tmp_path):
        _, target, install_dir = self._install(tmp_path)
        (install_dir / "mpv.exe").write_bytes(b"BINARY-BYTES")
        with pytest.raises(fps.PlayerSidecarError, match="content changed"):
            fps.verify_install(target, tmp_path / "player")

    def test_verify_detects_a_missing_file(self, tmp_path):
        _, target, install_dir = self._install(tmp_path)
        (install_dir / "mpv.exe").unlink()
        with pytest.raises(fps.PlayerSidecarError, match="missing"):
            fps.verify_install(target, tmp_path / "player")

    def test_verify_without_an_install_says_so(self, tmp_path):
        target = fps.parse_manifest(_manifest_dict()).target("win32-x64")
        with pytest.raises(fps.PlayerSidecarError, match="No install receipt"):
            fps.verify_install(target, tmp_path / "nothing-here")

    def test_verify_ignores_the_pin_unless_asked(self, tmp_path):
        """The install path wants a re-pin to mean "reinstall", not "fail"."""
        _, _, _ = self._install(tmp_path)
        repinned = fps.parse_manifest(
            _manifest_dict(
                version="v0.41.0-dev-gdef456",
                targets={
                    "win32-x64": {
                        "platform_dir": "win",
                        "asset": "mpv-new.zip",
                        "url": "https://example.invalid/mpv-new.zip",
                        "sha256": "1" * 64,
                        "size": 10,
                        "archive": "zip",
                        "install": ["mpv.exe"],
                        "binary": "mpv.exe",
                    }
                },
            )
        ).target("win32-x64")

        assert (
            fps.verify_install(repinned, tmp_path / "player")["target"] == "win32-x64"
        )

    def test_verify_can_reject_an_install_the_manifest_no_longer_pins(self, tmp_path):
        """An install from before a re-pin is intact and completely wrong.

        Every check above passes on it: the files are all there, the right size
        and the right bytes — of the *previous* build. Without this, a stale
        sidecar is verified as good and packaged, and the app ships a binary
        that the manifest, the NOTICE and the licence audit do not describe.
        """
        _, _, _ = self._install(tmp_path)
        repinned = fps.parse_manifest(
            _manifest_dict(
                version="v0.41.0-dev-gdef456",
                targets={
                    "win32-x64": {
                        "platform_dir": "win",
                        "asset": "mpv-new.zip",
                        "url": "https://example.invalid/mpv-new.zip",
                        "sha256": "1" * 64,
                        "size": 10,
                        "archive": "zip",
                        "install": ["mpv.exe"],
                        "binary": "mpv.exe",
                    }
                },
            )
        ).target("win32-x64")

        with pytest.raises(fps.PlayerSidecarError, match="manifest pins mpv-new.zip"):
            fps.verify_install(repinned, tmp_path / "player", match_manifest=True)

    def test_verify_accepts_the_install_the_manifest_does_pin(self, tmp_path):
        _, target, _ = self._install(tmp_path)

        receipt = fps.verify_install(target, tmp_path / "player", match_manifest=True)

        assert receipt["target"] == "win32-x64"


# ---------------------------------------------------------------------------
# Download behaviour
# ---------------------------------------------------------------------------


class TestDownload:
    def test_a_rotated_pin_is_reported_as_such(self, tmp_path, monkeypatch):
        """404 on this release tag means the pin expired, and the message has to
        say which command fixes it — not 'HTTP Error 404'."""

        def fake_urlopen(url, timeout=0):
            raise urllib.error.HTTPError(
                url, 404, "Not Found", email.message.Message(), None
            )

        monkeypatch.setattr(fps, "_urlopen", fake_urlopen)
        with pytest.raises(fps.AssetRotatedError) as excinfo:
            fps.download(
                "https://example.invalid/gone.zip", tmp_path / "x.zip", quiet=True
            )
        assert "--update-manifest" in str(excinfo.value)

    def test_a_rotated_pin_is_not_retried(self, tmp_path, monkeypatch):
        calls = []

        def fake_urlopen(url, timeout=0):
            calls.append(url)
            raise urllib.error.HTTPError(
                url, 404, "Not Found", email.message.Message(), None
            )

        monkeypatch.setattr(fps, "_urlopen", fake_urlopen)
        with pytest.raises(fps.AssetRotatedError):
            fps.download(
                "https://example.invalid/gone.zip", tmp_path / "x.zip", quiet=True
            )
        assert len(calls) == 1

    def test_offline_refuses_rather_than_reaching_the_network(
        self, tmp_path, monkeypatch
    ):
        def explode(*args, **kwargs):  # pragma: no cover - must not be called
            raise AssertionError("offline mode tried to open the network")

        monkeypatch.setattr(fps, "_urlopen", explode)
        target = fps.parse_manifest(_manifest_dict()).target("win32-x64")
        with pytest.raises(fps.PlayerSidecarError, match="--offline"):
            fps.cached_archive(target, tmp_path, offline=True, quiet=True)

    def test_a_verified_cache_entry_is_reused(self, tmp_path, monkeypatch):
        payload = b"cached archive bytes"
        digest = hashlib.sha256(payload).hexdigest()
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = digest
        target = fps.parse_manifest(data).target("win32-x64")
        (tmp_path / target.asset).write_bytes(payload)

        def explode(*args, **kwargs):  # pragma: no cover - must not be called
            raise AssertionError("re-downloaded a file already in the cache")

        monkeypatch.setattr(fps, "_urlopen", explode)
        assert fps.cached_archive(target, tmp_path, offline=False, quiet=True).exists()

    def test_a_corrupt_cache_entry_is_discarded_and_refetched(
        self, tmp_path, monkeypatch
    ):
        payload = b"good bytes"
        digest = hashlib.sha256(payload).hexdigest()
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = digest
        target = fps.parse_manifest(data).target("win32-x64")
        (tmp_path / target.asset).write_bytes(b"corrupt")

        downloaded = {}

        def fake_download(url, dest, expected_sha256="", quiet=False, **kwargs):
            downloaded["url"] = url
            dest.write_bytes(payload)
            return dest

        monkeypatch.setattr(fps, "download", fake_download)
        result = fps.cached_archive(target, tmp_path, offline=False, quiet=True)
        assert downloaded["url"] == target.url
        assert result.read_bytes() == payload


class TestMirror:
    """DIST-04, DEC-175: CuePoint's own release is tried first, upstream second."""

    PAYLOAD = b"the pinned archive"

    def _target(self):
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = hashlib.sha256(
            self.PAYLOAD
        ).hexdigest()
        manifest = fps.parse_manifest(data)
        return manifest, manifest.target("win32-x64")

    @staticmethod
    def _response(payload: bytes):
        class _Response(io.BytesIO):
            headers = {"Content-Length": str(len(payload))}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return _Response(payload)

    def _serve(self, monkeypatch, routes: dict):
        """Route URLs to bytes, or to an HTTP status int; record what was asked."""
        asked = []

        def fake_urlopen(url, timeout=0):
            asked.append(url)
            result = routes[url]
            if isinstance(result, int):
                raise urllib.error.HTTPError(
                    url, result, "err", email.message.Message(), None
                )
            return self._response(result)

        monkeypatch.setattr(fps, "_urlopen", fake_urlopen)
        return asked

    def test_mirror_url_shape(self):
        url = fps.mirror_url("v0.41.0-dev-gabc", "mpv-win.zip")
        assert url == (
            "https://github.com/stuchain/CuePoint/releases/download/"
            "sidecar-mpv-v0.41.0-dev-gabc/mpv-win.zip"
        )

    def test_the_mirror_is_tried_first(self, tmp_path, monkeypatch):
        manifest, target = self._target()
        mirror = fps.mirror_url(manifest.version, target.asset)
        asked = self._serve(monkeypatch, {mirror: self.PAYLOAD})
        result = fps.cached_archive(
            target, tmp_path, offline=False, quiet=True, mirror_version=manifest.version
        )
        assert result.read_bytes() == self.PAYLOAD
        assert asked == [mirror]

    def test_a_mirror_404_falls_back_to_upstream_without_retrying(
        self, tmp_path, monkeypatch
    ):
        manifest, target = self._target()
        mirror = fps.mirror_url(manifest.version, target.asset)
        asked = self._serve(monkeypatch, {mirror: 404, target.url: self.PAYLOAD})
        result = fps.cached_archive(
            target, tmp_path, offline=False, quiet=True, mirror_version=manifest.version
        )
        assert result.read_bytes() == self.PAYLOAD
        assert asked == [mirror, target.url]

    def test_a_mirror_network_failure_falls_back_to_upstream(
        self, tmp_path, monkeypatch
    ):
        manifest, target = self._target()
        mirror = fps.mirror_url(manifest.version, target.asset)
        asked = []

        def fake_urlopen(url, timeout=0):
            asked.append(url)
            if url == mirror:
                raise urllib.error.URLError("no route")
            return self._response(self.PAYLOAD)

        monkeypatch.setattr(fps, "_urlopen", fake_urlopen)
        result = fps.cached_archive(
            target, tmp_path, offline=False, quiet=True, mirror_version=manifest.version
        )
        assert result.read_bytes() == self.PAYLOAD
        assert asked[-1] == target.url

    def test_a_hash_mismatch_from_the_mirror_fails_without_trying_upstream(
        self, tmp_path, monkeypatch
    ):
        manifest, target = self._target()
        mirror = fps.mirror_url(manifest.version, target.asset)
        asked = self._serve(
            monkeypatch, {mirror: b"tampered", target.url: self.PAYLOAD}
        )
        with pytest.raises(fps.ChecksumMismatchError):
            fps.cached_archive(
                target,
                tmp_path,
                offline=False,
                quiet=True,
                mirror_version=manifest.version,
            )
        assert asked == [mirror]
        assert not (tmp_path / target.asset).exists()

    def test_a_hash_mismatch_from_upstream_fails(self, tmp_path, monkeypatch):
        manifest, target = self._target()
        mirror = fps.mirror_url(manifest.version, target.asset)
        asked = self._serve(monkeypatch, {mirror: 404, target.url: b"tampered"})
        with pytest.raises(fps.ChecksumMismatchError):
            fps.cached_archive(
                target,
                tmp_path,
                offline=False,
                quiet=True,
                mirror_version=manifest.version,
            )
        assert asked == [mirror, target.url]

    def test_both_sources_missing_reports_the_rotated_pin(self, tmp_path, monkeypatch):
        manifest, target = self._target()
        mirror = fps.mirror_url(manifest.version, target.asset)
        self._serve(monkeypatch, {mirror: 404, target.url: 404})
        with pytest.raises(fps.AssetRotatedError, match="--update-manifest"):
            fps.cached_archive(
                target,
                tmp_path,
                offline=False,
                quiet=True,
                mirror_version=manifest.version,
            )

    def test_install_target_passes_the_manifest_version(self, tmp_path, monkeypatch):
        manifest, target = self._target()
        seen = {}

        def fake_cached(t, cache_dir, *, offline, quiet=False, mirror_version=""):
            seen["version"] = mirror_version
            raise fps.PlayerSidecarError("stop here")

        monkeypatch.setattr(fps, "cached_archive", fake_cached)
        with pytest.raises(fps.PlayerSidecarError, match="stop here"):
            fps.install_target(
                manifest,
                target,
                dest_root=tmp_path / "d",
                cache_dir=tmp_path / "c",
                quiet=True,
            )
        assert seen["version"] == manifest.version

    def test_download_archives_writes_every_supported_target(
        self, tmp_path, monkeypatch
    ):
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = hashlib.sha256(
            self.PAYLOAD
        ).hexdigest()
        manifest = fps.parse_manifest(data)
        manifest_path = tmp_path / "m.json"
        manifest_path.write_text(json.dumps(data), encoding="utf-8")
        self._serve(monkeypatch, {manifest.target("win32-x64").url: self.PAYLOAD})
        out = tmp_path / "out"
        rc = fps.main(
            ["--manifest", str(manifest_path), "--download-archives", str(out), "-q"]
        )
        assert rc == 0
        assert (out / "mpv.zip").read_bytes() == self.PAYLOAD


# ---------------------------------------------------------------------------
# Smoke test logic
# ---------------------------------------------------------------------------


class TestSmokeTestLogic:
    def test_decoder_ids_match_at_the_start_of_an_entry(self):
        listing = "    flac - FLAC (Free Lossless Audio Codec)\n    alac - ALAC\n"
        assert fps._lists_decoder(listing, "flac")
        assert fps._lists_decoder(listing, "alac")

    def test_a_description_mentioning_a_codec_does_not_count(self):
        """`--ad=help` describes 'FLAC' in prose; only the id column counts."""
        listing = "    pcm_s16le - PCM signed 16-bit (not flac)\n"
        assert not fps._lists_decoder(listing, "flac")

    def test_missing_binary_is_a_smoke_failure(self, tmp_path):
        manifest = fps.parse_manifest(_manifest_dict())
        with pytest.raises(fps.SmokeTestError, match="not found"):
            fps.smoke_test(manifest, tmp_path / "nope.exe", quiet=True)

    def test_wrong_version_is_rejected(self, tmp_path, monkeypatch):
        binary = tmp_path / "mpv.exe"
        binary.write_bytes(b"x")
        manifest = fps.parse_manifest(_manifest_dict())
        monkeypatch.setattr(fps, "_run", lambda *a, **k: "mpv v0.30.0-something")
        with pytest.raises(fps.SmokeTestError, match="not the pinned build"):
            fps.smoke_test(manifest, binary, quiet=True)

    def test_missing_decoder_is_rejected(self, tmp_path, monkeypatch):
        binary = tmp_path / "mpv.exe"
        binary.write_bytes(b"x")
        manifest = fps.parse_manifest(_manifest_dict())

        def fake_run(_binary, args, timeout=60):
            if args[0] == "--version":
                return f"mpv {manifest.version}"
            if args[0] == "--ad=help":
                return "    alac - ALAC\n"  # no flac
            return "--input-ipc-server"

        monkeypatch.setattr(fps, "_run", fake_run)
        with pytest.raises(fps.SmokeTestError, match="missing decoders"):
            fps.smoke_test(manifest, binary, quiet=True)

    def test_missing_option_is_rejected(self, tmp_path, monkeypatch):
        binary = tmp_path / "mpv.exe"
        binary.write_bytes(b"x")
        manifest = fps.parse_manifest(_manifest_dict())

        def fake_run(_binary, args, timeout=60):
            if args[0] == "--version":
                return f"mpv {manifest.version}"
            if args[0] == "--ad=help":
                return "    flac - FLAC\n"
            return "--audio-device --gapless-audio"  # no --input-ipc-server

        monkeypatch.setattr(fps, "_run", fake_run)
        with pytest.raises(fps.SmokeTestError, match="missing options"):
            fps.smoke_test(manifest, binary, quiet=True)

    def test_a_matching_binary_passes(self, tmp_path, monkeypatch):
        binary = tmp_path / "mpv.exe"
        binary.write_bytes(b"x")
        manifest = fps.parse_manifest(_manifest_dict())

        def fake_run(_binary, args, timeout=60):
            if args[0] == "--version":
                return f"mpv {manifest.version} (build)"
            if args[0] == "--ad=help":
                return "    flac - FLAC\n"
            return " --input-ipc-server  --audio-device"

        monkeypatch.setattr(fps, "_run", fake_run)
        fps.smoke_test(manifest, binary, quiet=True)  # must not raise


class TestRmsHelper:
    def test_silence_is_zero(self):
        assert fps._rms_16bit(b"\x00" * 100) == 0.0

    def test_a_tone_is_not(self):
        import struct

        pcm = b"".join(
            struct.pack("<h", 10000 if i % 2 else -10000) for i in range(100)
        )
        assert fps._rms_16bit(pcm) == pytest.approx(10000, rel=0.01)

    def test_odd_trailing_byte_does_not_crash(self):
        assert fps._rms_16bit(b"\x00\x01\x02") >= 0.0


# ---------------------------------------------------------------------------
# CLI behaviour
# ---------------------------------------------------------------------------


class TestCli:
    def test_unsupported_platform_is_a_notice_not_a_failure(self, monkeypatch, capsys):
        """CI runs this job on ubuntu too; Linux is documented best-effort, so
        the build must continue rather than fail."""
        monkeypatch.setattr(fps, "host_target_key", lambda *a, **k: "linux-x64")
        data = _manifest_dict()
        data["targets"]["linux-x64"] = {
            "supported": False,
            "platform_dir": "linux",
            "note": "use CUEPOINT_MPV_PATH",
        }
        monkeypatch.setattr(
            fps, "load_manifest", lambda *a, **k: fps.parse_manifest(data)
        )

        assert fps.main([]) == 0
        out = capsys.readouterr().out
        assert "NOTICE" in out and "CUEPOINT_MPV_PATH" in out

    def test_unpinned_platform_fails_with_the_known_targets(self, monkeypatch, capsys):
        monkeypatch.setattr(fps, "host_target_key", lambda *a, **k: "freebsd-x64")
        monkeypatch.setattr(
            fps, "load_manifest", lambda *a, **k: fps.parse_manifest(_manifest_dict())
        )
        assert fps.main([]) == 2
        assert "win32-x64" in capsys.readouterr().err

    def test_print_path_reports_the_installed_location(
        self, monkeypatch, capsys, tmp_path
    ):
        monkeypatch.setattr(fps, "host_target_key", lambda *a, **k: "win32-x64")
        monkeypatch.setattr(
            fps, "load_manifest", lambda *a, **k: fps.parse_manifest(_manifest_dict())
        )
        assert fps.main(["--print-path", "--dest", str(tmp_path)]) == 0
        printed = capsys.readouterr().out.strip()
        assert printed == str(tmp_path / "win" / "mpv.exe")

    def test_errors_are_reported_without_a_traceback(self, monkeypatch, capsys):
        def boom(*a, **k):
            raise fps.PlayerSidecarError("something specific went wrong")

        monkeypatch.setattr(fps, "load_manifest", boom)
        assert fps.main(["--target", "win32-x64"]) == 1
        assert "something specific went wrong" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# The waveform analysis check (WAVE-01)
# ---------------------------------------------------------------------------


def _decode_module():
    """The decoder module as the check loads it, by file."""
    return fps._load_audio_decode()


def _flat_or_banded(module, frames: int, banded: bool, loudness=None):
    """An envelope of three equal sections, each in its own band or in none.

    Measured at EBU Tech 3341's level unless ``loudness`` says otherwise, so the
    loudness check passes wherever a test is about something else.
    """
    from array import array

    # The fixture's sections are two seconds each; a short stand-in is thirds.
    section = round(fps.SECTION_SECONDS * module.ENVELOPE_RATE_HZ)
    third = section if frames >= 3 * section else frames // 3
    bands = {name: array("f", [0.0] * frames) for name in module.BANDS}
    for index, name in enumerate(("low", "mid", "high")):
        for i in range(index * third, (index + 1) * third):
            bands["full"][i] = 0.4
            if banded:
                bands[name][i] = 0.4
            else:
                for each in ("low", "mid", "high"):
                    bands[each][i] = 0.2
    if loudness is None:
        level = fps.EBU_3341_LEVEL_DBFS
        loudness = module.Loudness(level, level, None)
    return module.Envelope(rate_hz=module.ENVELOPE_RATE_HZ, loudness=loudness, **bands)


class TestAnalysisCheck:
    FIXTURE = fps.FIXTURE_DIR / fps.ANALYSIS_FIXTURE

    def _expected_frames(self) -> int:
        return round(fps.flac_duration_seconds(self.FIXTURE) * 150)

    def _patched(self, monkeypatch, module, decode):
        """The check, made to use ``module`` with ``decode`` in it.

        One module object throughout: each load makes new exception classes,
        and the check catches only its own module's.
        """
        monkeypatch.setattr(module, "decode_envelope", decode)
        monkeypatch.setattr(fps, "_load_audio_decode", lambda: module)
        return module

    def test_the_flac_length_is_read_from_streaminfo(self):
        import mutagen

        expected = mutagen.File(self.FIXTURE).info.length
        assert fps.flac_duration_seconds(self.FIXTURE) == pytest.approx(expected)

    def test_a_file_that_is_not_flac_is_refused(self, tmp_path):
        other = tmp_path / "x.flac"
        other.write_bytes(b"RIFF" + b"\x00" * 60)
        with pytest.raises(fps.SmokeTestError, match="STREAMINFO"):
            fps.flac_duration_seconds(other)

    def test_every_option_analysis_uses_is_named_and_required(self):
        """The list the smoke test enforces is the list the decoder passes."""
        from cuepoint.data import audio_decode

        arguments = audio_decode.decoder_arguments(
            "mpv", "/a.flac", output="/dev/stdout", log_file="/x.log"
        )
        used = {
            a[2:].split("=", 1)[0]
            for a in arguments[1:]
            if a.startswith("--") and a != "--"
        } - {"no-config"}
        assert used == set(fps.ANALYSIS_OPTIONS)
        required = set(fps.load_manifest().required_options)
        assert set(fps.ANALYSIS_OPTIONS) <= required
        assert set(fps.PLAYBACK_OPTIONS) <= required
        # Playback turns these off so only files play (K4).
        assert {"ytdl", "load-scripts"} <= set(fps.PLAYBACK_OPTIONS)

    def test_bands_in_their_places_pass(self, monkeypatch, tmp_path):
        module = _decode_module()
        frames = self._expected_frames()
        seen = []

        def decode(source, binary, transport=None, **_):
            seen.append(transport)
            if Path(source).name == fps.ANALYSIS_FIXTURE:
                return _flat_or_banded(module, frames, banded=True)
            return _flat_or_banded(module, 60, banded=True)

        self._patched(monkeypatch, module, decode)
        lines = fps.check_analysis(tmp_path / "mpv", quiet=True)
        assert any("bands at least" in line for line in lines)
        assert module.TRANSPORT_FILE in seen

    def test_bands_that_are_not_split_fail(self, monkeypatch, tmp_path):
        """A dropped or reordered split must fail the check, not ship."""
        frames = self._expected_frames()
        module = _decode_module()
        self._patched(
            monkeypatch,
            module,
            lambda *a, **k: _flat_or_banded(module, frames, banded=False),
        )
        with pytest.raises(fps.SmokeTestError, match="wrong order"):
            fps.check_analysis(tmp_path / "mpv", quiet=True)

    def _delayed(self, module, samples: int):
        """The banded envelope, every band late (or early, when negative) by ``samples``."""
        from array import array

        made = _flat_or_banded(module, self._expected_frames(), banded=True)
        bands = {}
        for name in module.BANDS:
            band = made.band(name)
            if samples >= 0:
                shifted = array("f", [0.0] * samples) + band[: len(band) - samples]
            else:
                shifted = band[-samples:] + array("f", [0.0] * -samples)
            bands[name] = shifted
        return module.Envelope(
            rate_hz=module.ENVELOPE_RATE_HZ, loudness=made.loudness, **bands
        )

    def test_the_detail_steps_fall_in_their_places(self, monkeypatch, tmp_path):
        module = _decode_module()
        frames = self._expected_frames()
        self._patched(
            monkeypatch,
            module,
            lambda *a, **k: _flat_or_banded(module, frames, banded=True),
        )

        lines = fps.check_analysis(tmp_path / "mpv", quiet=True)

        detail = [line for line in lines if line.startswith("analysis detail")]
        # One line per transport this platform uses: Windows reads only from the file.
        transports = {module.default_transport(), module.TRANSPORT_FILE}
        assert len(detail) == len(transports)
        assert all("within 0 column of its place" in line for line in detail)

    @pytest.mark.parametrize("samples", [0, 1, 2, -2], ids=lambda n: f"{n}-samples")
    def test_a_delay_of_one_column_or_less_passes(self, monkeypatch, tmp_path, samples):
        """150 Hz samples are two to a 75 Hz column: 2 samples is one column."""
        module = _decode_module()
        envelope = self._delayed(module, samples)
        self._patched(monkeypatch, module, lambda *a, **k: envelope)

        lines = fps.check_analysis(tmp_path / "mpv", quiet=True)

        assert any(line.startswith("analysis detail") for line in lines)

    @pytest.mark.parametrize("samples", [6, -6], ids=["late", "early"])
    def test_a_decoder_delay_of_three_columns_fails(
        self, monkeypatch, tmp_path, samples
    ):
        module = _decode_module()
        envelope = self._delayed(module, samples)
        self._patched(monkeypatch, module, lambda *a, **k: envelope)

        with pytest.raises(fps.SmokeTestError, match="beat grid") as failure:
            fps.check_analysis(tmp_path / "mpv", quiet=True)

        assert "should fall at" in str(failure.value)
        assert "at most 1 column" in str(failure.value)

    def test_a_band_with_no_step_is_not_found(self):
        silent = bytes(100)
        loud = bytes([200]) * 100

        assert math.isnan(fps._detail_edge(silent, True, 50, 20))
        assert math.isnan(fps._detail_edge(loud, False, 50, 20))
        # A step is found where it is: loud from column 50 on.
        step = bytes(50) + bytes([200]) * 50
        assert fps._detail_edge(step, True, 50, 20) == 50.0
        assert fps._detail_edge(step[::-1], False, 50, 20) == 50.0

    def test_the_detail_check_is_the_documented_one(self):
        assert fps.SECTION_SECONDS == 2.0
        assert fps.MAX_DETAIL_EDGE_COLUMNS == 1.0
        assert "check_detail_alignment" in fps.check_analysis.__doc__

    def test_a_padded_envelope_fails(self, monkeypatch, tmp_path):
        module = _decode_module()
        frames = self._expected_frames() + 60
        self._patched(
            monkeypatch,
            module,
            lambda *a, **k: _flat_or_banded(module, frames, banded=True),
        )
        with pytest.raises(fps.SmokeTestError, match="padded"):
            fps.check_analysis(tmp_path / "mpv", quiet=True)

    def test_a_pipeline_failure_fails(self, monkeypatch, tmp_path):
        module = _decode_module()

        def decode(*_a, **_k):
            raise module.DecoderUnavailable("the analysis filters did not run")

        self._patched(monkeypatch, module, decode)
        with pytest.raises(fps.SmokeTestError, match="did not run"):
            fps.check_analysis(tmp_path / "mpv", quiet=True)

    def test_the_ebu_3341_case_is_written_as_the_case_says(self, tmp_path):
        import math
        import wave

        case = tmp_path / "case.wav"
        fps.write_ebu_3341_case(case)

        with wave.open(str(case), "rb") as read:
            assert read.getnchannels() == 2
            assert read.getsampwidth() == 3
            assert read.getframerate() == 48_000
            assert read.getnframes() == 20 * 48_000
            first = read.readframes(48)
        samples = [
            int.from_bytes(first[i : i + 3], "little", signed=True)
            for i in range(0, len(first), 3)
        ]
        left, right = samples[0::2], samples[1::2]
        assert left == right
        peak = 20 * math.log10(max(left) / (2**23 - 1))
        assert peak == pytest.approx(-23.0, abs=1e-4)

    @pytest.mark.parametrize(
        "reading",
        [
            None,
            (-23.2, -23.0, None),
            (-23.0, -22.8, None),
            (None, -23.0, "too_quiet"),
        ],
        ids=["not-measured", "lufs-off", "peak-off", "no-value"],
    )
    def test_a_meter_that_misreads_the_ebu_case_fails(
        self, monkeypatch, tmp_path, reading
    ):
        module = _decode_module()
        frames = self._expected_frames()
        loudness = module.NOT_MEASURED if reading is None else module.Loudness(*reading)

        def decode(source, binary, transport=None, **_):
            if Path(source).name.startswith("ebu-3341"):
                return _flat_or_banded(module, 60, True, loudness)
            if Path(source).name == fps.ANALYSIS_FIXTURE:
                return _flat_or_banded(module, frames, banded=True)
            return _flat_or_banded(module, 60, banded=True)

        self._patched(monkeypatch, module, decode)
        with pytest.raises(fps.SmokeTestError, match="EBU Tech 3341"):
            fps.check_analysis(tmp_path / "mpv", quiet=True)

    def test_the_ebu_case_within_its_tolerance_passes(self, monkeypatch, tmp_path):
        module = _decode_module()
        reading = module.Loudness(-23.1, -22.9, None)
        self._patched(
            monkeypatch,
            module,
            lambda *a, **k: _flat_or_banded(module, 60, True, reading),
        )
        assert "-23.1 LUFS" in fps.check_loudness(tmp_path / "mpv", quiet=True)

    def test_a_named_mpv_that_does_not_exist_is_refused(self, tmp_path, capsys):
        assert fps.main(["--mpv", str(tmp_path / "no-mpv"), "--check-analysis"]) == 2
        assert "No mpv" in capsys.readouterr().err

    def test_a_named_mpv_is_checked_without_the_manifest(self, tmp_path, monkeypatch):
        binary = tmp_path / "mpv"
        binary.write_bytes(b"x")
        checked = []
        monkeypatch.setattr(
            fps, "check_analysis", lambda b, **k: checked.append(("analysis", b))
        )
        monkeypatch.setattr(
            fps, "check_formats", lambda b, **k: checked.append(("formats", b))
        )

        def refuse(*_a, **_k):
            raise AssertionError("the manifest must not be read")

        monkeypatch.setattr(fps, "load_manifest", refuse)
        assert fps.main(["--mpv", str(binary), "--check-analysis"]) == 0
        assert checked == [("analysis", binary)]


class TestAnalysisWorkerCheck:
    """The frozen engine's worker, held to the in-process bytes (C19g).

    The engine is a Python program that prints a prepared line, so what is
    tested is what the check requires of the line, not the engine.
    """

    @staticmethod
    def _computed():
        from cuepoint.data.audio_decode import Loudness
        from cuepoint.services.waveform_computer import Computed

        return Computed(
            "ready",
            None,
            b"overview",
            1234,
            Loudness(-14.0, -1.5, None),
            b"detail",
            0,
        )

    @staticmethod
    def _sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _line(self, **overrides):
        line = {
            "outcome": "ready",
            "reason": None,
            "overview_sha256": self._sha(b"overview"),
            "detail_sha256": self._sha(b"detail"),
            "duration_ms": 1234,
            "loudness": {
                "integrated_lufs": -14.0,
                "peak_dbfs": -1.5,
                "reason": None,
            },
            "decode_errors": 0,
            "worker": True,
            "frozen": False,
            "home": None,
            "worker_home": None,
            "worker_pid": 4242,
            "start_seconds": 0.42,
        }
        line.update(overrides)
        return line

    def _engine(self, tmp_path, line=None, *, text=None, code=0):
        program = tmp_path / "engine.py"
        said = text if text is not None else json.dumps(line)
        program.write_text(
            "import sys\nsys.stdout.write(%r + '\\n')\nsys.exit(%d)\n" % (said, code),
            encoding="utf-8",
        )
        return [sys.executable, str(program)]

    @pytest.fixture(autouse=True)
    def in_process(self, monkeypatch):
        monkeypatch.setattr(
            fps, "_compute_in_process", lambda binary, fixture: self._computed()
        )

    def _check(self, tmp_path, engine):
        return fps.check_analysis_worker(
            tmp_path / "mpv", engine, fps.FIXTURE_DIR, quiet=True
        )

    def test_the_same_bytes_from_a_source_worker_pass(self, tmp_path):
        lines = self._check(tmp_path, self._engine(tmp_path, self._line()))
        assert lines == [
            "analysis worker (source): started in 0.42 s, same bytes as in-process"
        ]

    def test_a_frozen_worker_in_its_parents_folder_passes(self, tmp_path):
        engine = self._engine(
            tmp_path,
            self._line(frozen=True, home="/tmp/_MEI1", worker_home="/tmp/_MEI1"),
        )
        assert "analysis worker (frozen)" in self._check(tmp_path, engine)[0]

    def test_it_runs_the_engine_with_the_flag_the_decoder_and_the_fixture(
        self, tmp_path, monkeypatch
    ):
        seen = {}
        real = subprocess.run

        def run(command, **kwargs):
            seen["command"] = command
            seen["timeout"] = kwargs.get("timeout")
            return real(command, **kwargs)

        monkeypatch.setattr(fps.subprocess, "run", run)
        self._check(tmp_path, self._engine(tmp_path, self._line()))
        assert seen["command"][-3:] == [
            "--analysis-selftest",
            str(tmp_path / "mpv"),
            str(fps.FIXTURE_DIR / fps.ANALYSIS_FIXTURE),
        ]
        assert seen["timeout"] == 180

    @pytest.mark.parametrize(
        "overrides, message",
        [
            ({"overview_sha256": "0" * 64}, "overview"),
            ({"detail_sha256": "0" * 64}, "detail"),
            ({"detail_sha256": None}, "detail"),
            ({"duration_ms": 1235}, "duration"),
            (
                {
                    "loudness": {
                        "integrated_lufs": -13.0,
                        "peak_dbfs": -1.5,
                        "reason": None,
                    }
                },
                "loudness",
            ),
            ({"decode_errors": 2}, "decode errors"),
            ({"worker": False}, "fell back"),
            ({"outcome": "failed", "reason": "no_audio"}, "failed"),
            (
                {"frozen": True, "home": "/tmp/_MEI1", "worker_home": "/tmp/_MEI2"},
                "unpacked",
            ),
            ({"frozen": True, "home": None, "worker_home": None}, "unpacked"),
            ({"frozen": True, "home": "/tmp/_MEI1", "worker_home": None}, "unpacked"),
        ],
    )
    def test_anything_less_than_the_same_bytes_in_a_worker_raises(
        self, tmp_path, overrides, message
    ):
        engine = self._engine(tmp_path, self._line(**overrides))
        with pytest.raises(fps.SmokeTestError, match=message):
            self._check(tmp_path, engine)

    @pytest.mark.skipif(sys.platform == "win32", reason="a shebang script")
    def test_a_sidecar_that_says_it_runs_from_source_raises(self, tmp_path):
        sidecar = tmp_path / "cuepoint-engine"
        sidecar.write_text(
            f"#!{sys.executable}\nimport sys\n"
            f"sys.stdout.write({json.dumps(self._line())!r} + '\\n')\n",
            encoding="utf-8",
        )
        sidecar.chmod(0o755)
        with pytest.raises(fps.SmokeTestError, match="not a packaged engine"):
            self._check(tmp_path, sidecar)

    def test_the_engine_runs_in_a_throwaway_home(self, tmp_path):
        said = tmp_path / "home.txt"
        program = tmp_path / "engine.py"
        program.write_text(
            "import os, sys\n"
            f"open({str(said)!r}, 'w').write(os.environ['CUEPOINT_HOME'])\n"
            f"sys.stdout.write({json.dumps(self._line())!r} + '\\n')\n",
            encoding="utf-8",
        )
        self._check(tmp_path, [sys.executable, str(program)])
        home = said.read_text(encoding="utf-8")
        assert home and home != os.environ.get("CUEPOINT_HOME")
        assert not os.path.exists(home)

    def test_a_non_zero_exit_raises(self, tmp_path):
        engine = self._engine(tmp_path, self._line(), code=1)
        with pytest.raises(fps.SmokeTestError, match="exit"):
            self._check(tmp_path, engine)

    @pytest.mark.parametrize("text", ["", "not json", "[1, 2]", "{"])
    def test_output_that_is_not_the_line_raises(self, tmp_path, text):
        with pytest.raises(fps.SmokeTestError, match="line"):
            self._check(tmp_path, self._engine(tmp_path, text=text))

    def test_an_engine_that_cannot_be_run_raises(self, tmp_path):
        with pytest.raises(fps.SmokeTestError, match="run"):
            self._check(tmp_path, tmp_path / "no-engine")

    def test_a_missing_fixture_raises(self, tmp_path):
        with pytest.raises(fps.SmokeTestError, match="fixture"):
            fps.check_analysis_worker(
                tmp_path / "mpv", self._engine(tmp_path, self._line()), tmp_path
            )

    def test_auto_is_the_built_sidecar_for_this_platform(self, tmp_path):
        build = _load_sibling("build_engine_sidecar")
        name = "cuepoint-engine.exe" if sys.platform == "win32" else "cuepoint-engine"
        sidecar = tmp_path / build.platform_dir() / name
        sidecar.parent.mkdir()
        sidecar.write_bytes(b"x")
        assert fps.resolve_engine("auto", tmp_path) == sidecar
        # Without a folder named, it looks where the build puts it.
        folder = build.RESOURCES_ROOT / build.platform_dir()
        try:
            found = fps.resolve_engine("auto")
        except fps.SmokeTestError as error:
            assert str(folder) in str(error)
        else:
            assert found.parent == folder

    def test_a_missing_sidecar_is_an_error_not_a_skip(self, tmp_path):
        with pytest.raises(fps.SmokeTestError, match="build_engine_sidecar"):
            fps.resolve_engine("auto", tmp_path)

    def test_source_is_python_dash_m_the_engine(self):
        assert fps.resolve_engine("source") == [
            sys.executable,
            "-m",
            "cuepoint.engine",
        ]

    def test_any_other_value_is_a_path_to_an_engine(self, tmp_path):
        engine = tmp_path / "engine"
        engine.write_bytes(b"x")
        assert fps.resolve_engine(str(engine)) == engine
        with pytest.raises(fps.SmokeTestError, match="No engine"):
            fps.resolve_engine(str(tmp_path / "nope"))

    def test_the_flag_defaults_to_auto(self):
        parse = fps.build_parser().parse_args
        assert parse(["--check-analysis-worker"]).check_analysis_worker == "auto"
        assert parse(["--check-analysis-worker", "source"]).check_analysis_worker == (
            "source"
        )
        assert parse([]).check_analysis_worker is None

    def test_a_named_mpv_runs_the_check_on_it(self, tmp_path, monkeypatch):
        binary = tmp_path / "mpv"
        binary.write_bytes(b"x")
        checked = []
        monkeypatch.setattr(fps, "resolve_engine", lambda spec, *_a: ["engine", spec])
        monkeypatch.setattr(
            fps,
            "check_analysis_worker",
            lambda b, e, *a, **k: checked.append((b, e)),
        )
        monkeypatch.setattr(fps, "load_manifest", lambda *_a: pytest.fail("manifest"))
        code = fps.main(["--mpv", str(binary), "--check-analysis-worker", "source"])
        assert code == 0
        assert checked == [(binary, ["engine", "source"])]

    def test_without_a_pinned_binary_it_is_a_notice_like_the_other_checks(
        self, monkeypatch, capsys
    ):
        manifest = fps.load_manifest()
        target = manifest.targets["linux-x64"]
        assert not target.supported
        monkeypatch.setattr(fps, "host_target_key", lambda *a, **k: "linux-x64")
        monkeypatch.setattr(
            fps,
            "check_analysis_worker",
            lambda *a, **k: pytest.fail("there is no binary to check with"),
        )
        assert fps.main(["--check-analysis-worker", "auto"]) == 0
        assert "NOTICE" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Windows: the Visual C++ runtime and the import check
# ---------------------------------------------------------------------------


def _pe(imports=(), delay=(), magic=0x20B, machine=0x8664) -> bytes:
    """A tiny PE32/PE32+ image: one section holding both import tables."""
    is64 = magic == 0x20B
    opt_size = 240 if is64 else 224
    dirs_off = 112 if is64 else 96
    pe_off = 0x40
    raw = 0x400
    va = 0x1000
    body = bytearray()
    names = {}

    def name_at(n: str) -> int:
        if n not in names:
            names[n] = len(body)
            body.extend(n.encode() + b"\0")
        return va + names[n]

    imp_rvas = [name_at(n) for n in imports]
    delay_rvas = [name_at(n) for n in delay]
    while len(body) % 8:
        body.append(0)
    imp_table = len(body)
    for rva in imp_rvas:
        body.extend(struct.pack("<5I", 0, 0, 0, rva, 0))
    body.extend(b"\0" * 20)
    delay_table = len(body)
    for rva in delay_rvas:
        body.extend(struct.pack("<8I", 1, rva, 0, 0, 0, 0, 0, 0))
    body.extend(b"\0" * 32)

    dos = bytearray(pe_off)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, pe_off)
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, opt_size, 0x22)
    opt = bytearray(opt_size)
    struct.pack_into("<H", opt, 0, magic)
    struct.pack_into("<I", opt, dirs_off - 4, 16)
    if imports:
        struct.pack_into(
            "<II", opt, dirs_off + 8, va + imp_table, 20 * (len(imports) + 1)
        )
    if delay:
        struct.pack_into(
            "<II", opt, dirs_off + 8 * 13, va + delay_table, 32 * (len(delay) + 1)
        )
    section = struct.pack(
        "<8sIIIIIIHHI", b".rdata", len(body), va, len(body), raw, 0, 0, 0, 0, 0
    )
    out = bytearray(dos + coff + opt + section)
    out.extend(b"\0" * (raw - len(out)))
    out.extend(body)
    return bytes(out)


class TestPeImports:
    def test_reads_the_import_directory(self):
        assert fps.read_pe_imports(_pe(["KERNEL32.dll", "VCRUNTIME140.dll"])) == [
            "KERNEL32.dll",
            "VCRUNTIME140.dll",
        ]

    def test_reads_the_delay_import_directory_too(self):
        data = _pe(["KERNEL32.dll"], delay=["vulkan-1.dll"])
        assert fps.read_pe_imports(data) == ["KERNEL32.dll", "vulkan-1.dll"]

    def test_reads_a_pe32_image(self):
        assert fps.read_pe_imports(_pe(["USER32.dll"], magic=0x10B)) == ["USER32.dll"]

    def test_an_image_without_imports_has_none(self):
        assert fps.read_pe_imports(_pe()) == []

    def test_rejects_bytes_that_are_not_pe(self):
        with pytest.raises(fps.PEFormatError):
            fps.read_pe_imports(b"not a pe file at all" * 10)
        with pytest.raises(fps.PEFormatError):
            fps.read_pe_imports(b"MZ" + b"\0" * 100)


class TestPeTruncated:
    def test_truncated_anywhere_is_a_pe_format_error(self):
        data = _pe(["KERNEL32.dll", "MSVCP140.dll"], delay=["vulkan-1.dll"])
        for cut in range(0, len(data) - 1, 7):
            try:
                fps.read_pe_imports(data[:cut])
            except fps.PEFormatError:
                pass

    def test_a_cut_inside_the_headers_is_a_pe_format_error(self):
        data = _pe(["KERNEL32.dll"])
        for cut in (0x3C, 0x44, 0x60, 0x100):
            with pytest.raises(fps.PEFormatError):
                fps.read_pe_imports(data[:cut])

    def test_a_cut_before_the_import_table_is_a_pe_format_error(self):
        data = _pe(["KERNEL32.dll"])
        with pytest.raises(fps.PEFormatError):
            fps.read_pe_imports(data[:0x400])

    def test_an_unterminated_name_is_a_pe_format_error(self):
        data = _pe(["KERNEL32.dll"])
        marker = data.index(b"KERNEL32.dll") + len("KERNEL32.dll")
        with pytest.raises(fps.PEFormatError):
            fps.read_pe_imports(data[:marker])

    def test_an_exe_with_no_imports_fails_the_check(self, tmp_path):
        (tmp_path / "mpv.exe").write_bytes(_pe())
        with pytest.raises(fps.PEFormatError, match="kernel32"):
            fps.check_imports(tmp_path / "mpv.exe", quiet=True)


class TestRealMpvImports:
    """The import list of the pinned mpv.exe, read from a real copy."""

    REAL_IMPORTS = [
        "vulkan-1.dll",
        "KERNEL32.dll",
        "ole32.dll",
        "GDI32.dll",
        "USER32.dll",
        "ntdll.dll",
        "AVRT.dll",
        "dwmapi.dll",
        "IMM32.dll",
        "api-ms-win-core-path-l1-1-0.dll",
        "api-ms-win-shcore-scaling-l1-1-1.dll",
        "UxTheme.dll",
        "VERSION.dll",
        "OPENGL32.dll",
        "ADVAPI32.dll",
        "SHELL32.dll",
        "MSVCP140.dll",
        "bcrypt.dll",
        "SHLWAPI.dll",
        "dwrite.dll",
        "WS2_32.dll",
        "ncrypt.dll",
        "CRYPT32.dll",
        "Secur32.dll",
        "api-ms-win-core-synch-l1-2-0.dll",
        "USERENV.dll",
        "bcryptprimitives.dll",
        "oleaut32.dll",
        "api-ms-win-core-winrt-error-l1-1-0.dll",
        "icu.dll",
        "Normaliz.dll",
        "WLDAP32.dll",
        "api-ms-win-core-winrt-l1-1-0.dll",
        "api-ms-win-core-winrt-error-l1-1-1.dll",
        "VCRUNTIME140.dll",
        "VCRUNTIME140_1.dll",
    ] + [
        f"api-ms-win-crt-{n}-l1-1-0.dll"
        for n in (
            "time",
            "locale",
            "stdio",
            "runtime",
            "filesystem",
            "heap",
            "math",
            "convert",
            "multibyte",
            "string",
            "environment",
            "utility",
        )
    ]

    SHIPPED = [*fps.VC_RUNTIME_DLLS, fps.VULKAN_LOADER_DLL]

    def test_resolves_with_the_runtime_and_the_vulkan_loader_shipped(self):
        assert fps.unresolved_imports(self.REAL_IMPORTS, self.SHIPPED) == []

    def test_the_vulkan_loader_is_unresolved_unless_shipped(self):
        got = fps.unresolved_imports(self.REAL_IMPORTS, fps.VC_RUNTIME_DLLS)
        assert [d.lower() for d in got] == ["vulkan-1.dll"]

    def test_the_runtime_and_the_loader_are_all_that_is_missing_without_them(self):
        assert sorted(
            d.lower() for d in fps.unresolved_imports(self.REAL_IMPORTS, [])
        ) == sorted([*fps.VC_RUNTIME_DLLS, "vulkan-1.dll"])

    def test_the_same_list_survives_a_pe_round_trip(self, tmp_path):
        (tmp_path / "mpv.exe").write_bytes(_pe(self.REAL_IMPORTS))
        assert fps.read_pe_imports((tmp_path / "mpv.exe").read_bytes()) == (
            self.REAL_IMPORTS
        )


class TestCrtVersionSort:
    def test_numeric_order_and_non_numeric_names_are_ignored(self, tmp_path):
        redist = tmp_path / "VC" / "Redist" / "MSVC"
        for ver in ("14.9.1", "14.38.33135", "v143", "14.8.0"):
            crt = redist / ver / "x64" / "Microsoft.VC143.CRT"
            crt.mkdir(parents=True)
            for n in fps.VC_RUNTIME_DLLS:
                (crt / n).write_bytes(b"x")
        found = fps._newest_crt_dir(tmp_path)
        assert found is not None and found.parts[-3] == "14.38.33135"


class TestUnresolvedImports:
    def test_system_api_sets_and_listed_dlls_are_expected(self):
        imports = [
            "KERNEL32.dll",
            "api-ms-win-crt-runtime-l1-1-0.dll",
            "ICU.dll",
            "SHCORE.dll",
        ]
        assert fps.unresolved_imports(imports, []) == []

    def test_shipped_dlls_count_whatever_their_case(self):
        assert fps.unresolved_imports(["MSVCP140.dll"], ["msvcp140.dll"]) == []

    def test_the_vulkan_loader_is_not_a_system_dll(self):
        assert not hasattr(fps, "DRIVER_PROVIDED_DLLS")
        assert fps.unresolved_imports(["vulkan-1.dll"], []) == ["vulkan-1.dll"]
        assert fps.unresolved_imports(["Vulkan-1.dll"], ["vulkan-1.dll"]) == []

    def test_anything_else_is_reported_once(self):
        got = fps.unresolved_imports(
            ["MSVCP140.dll", "msvcp140.dll", "KERNEL32.dll"], []
        )
        assert got == ["MSVCP140.dll"]


class TestCheckImports:
    IMPORTS = ["KERNEL32.dll", "MSVCP140.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll"]

    def test_fails_when_the_runtime_is_not_shipped(self, tmp_path):
        (tmp_path / "mpv.exe").write_bytes(_pe(self.IMPORTS))
        with pytest.raises(
            fps.PlayerSidecarError, match="MSVCP140.dll.*VCRUNTIME140_1.dll"
        ):
            fps.check_imports(tmp_path / "mpv.exe", quiet=True)

    def test_passes_when_the_runtime_sits_beside_it(self, tmp_path):
        (tmp_path / "mpv.exe").write_bytes(_pe(self.IMPORTS))
        for name in fps.VC_RUNTIME_DLLS:
            (tmp_path / name).write_bytes(b"dll")
        assert fps.check_imports(tmp_path / "mpv.exe", quiet=True) == self.IMPORTS

    def test_a_missing_binary_is_an_error(self, tmp_path):
        with pytest.raises(fps.PlayerSidecarError, match="No player binary"):
            fps.check_imports(tmp_path / "mpv.exe")

    def test_the_command_line_check_fails_for_an_install_without_the_runtime(
        self, tmp_path
    ):
        install = tmp_path / "win-x64"
        install.mkdir()
        (install / "mpv.exe").write_bytes(_pe(self.IMPORTS))
        argv = ["--target", "win32-x64", "--check-imports", "--dest", str(tmp_path)]
        assert fps.main(argv) == 1


class TestVcRuntime:
    def _runtime(self, tmp_path) -> Path:
        d = tmp_path / "crt"
        d.mkdir()
        for name in fps.VC_RUNTIME_DLLS:
            (d / name).write_bytes(name.encode())
        return d

    def test_an_explicit_dir_is_used(self, tmp_path):
        d = self._runtime(tmp_path)
        assert fps.resolve_vc_runtime_dir(d) == d

    def test_the_environment_names_one_too(self, tmp_path, monkeypatch):
        d = self._runtime(tmp_path)
        monkeypatch.setenv(fps.VC_RUNTIME_ENV, str(d))
        assert fps.resolve_vc_runtime_dir() == d

    def test_a_dir_with_a_dll_missing_is_refused(self, tmp_path):
        d = self._runtime(tmp_path)
        (d / "vcruntime140_1.dll").unlink()
        with pytest.raises(fps.PlayerSidecarError, match="vcruntime140_1.dll"):
            fps.resolve_vc_runtime_dir(d)

    def test_a_windows_host_that_finds_nothing_fails_loudly(self, monkeypatch):
        monkeypatch.setattr(fps, "_host_is_windows", lambda: True)
        monkeypatch.setattr(fps, "find_vc_runtime_dir_with_vswhere", lambda: None)
        with pytest.raises(fps.PlayerSidecarError, match="--vc-runtime-dir"):
            fps.resolve_vc_runtime_dir()

    def test_a_windows_host_uses_vswhere(self, tmp_path, monkeypatch):
        d = self._runtime(tmp_path)
        monkeypatch.setattr(fps, "_host_is_windows", lambda: True)
        monkeypatch.setattr(fps, "find_vc_runtime_dir_with_vswhere", lambda: d)
        assert fps.resolve_vc_runtime_dir() == d

    def test_another_host_warns_and_goes_on(self, capsys):
        assert fps.resolve_vc_runtime_dir() is None
        assert "WARNING" in capsys.readouterr().err

    def test_install_copies_the_dlls_and_the_receipt_records_them(
        self, tmp_path, monkeypatch
    ):
        runtime = self._runtime(tmp_path)
        archive = tmp_path / "mpv.zip"
        _flat_zip(archive, {"mpv.exe": _pe(TestCheckImports.IMPORTS)})
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = hashlib.sha256(
            archive.read_bytes()
        ).hexdigest()
        manifest = fps.parse_manifest(data)
        target = manifest.target("win32-x64")
        monkeypatch.setattr(fps, "cached_archive", lambda *a, **k: archive)
        monkeypatch.setattr(fps, "copy_license_files", lambda *a, **k: None)

        fps.install_target(
            manifest,
            target,
            dest_root=tmp_path / "player",
            cache_dir=tmp_path / "c",
            run_smoke=False,
            quiet=True,
            vc_runtime_dir=runtime,
        )

        install_dir = fps.install_dir_for(target, tmp_path / "player")
        receipt = json.loads((install_dir / "installed.json").read_text())
        assert [e["name"] for e in receipt["vc_runtime"]] == list(fps.VC_RUNTIME_DLLS)
        for entry in receipt["vc_runtime"]:
            copied = install_dir / entry["name"]
            assert entry["size"] == copied.stat().st_size
            assert entry["sha256"] == hashlib.sha256(copied.read_bytes()).hexdigest()
        assert {f["path"] for f in receipt["files"]} >= set(fps.VC_RUNTIME_DLLS)
        fps.verify_install(target, tmp_path / "player")

    def test_a_failed_import_check_leaves_no_receipt(self, tmp_path, monkeypatch):
        runtime = self._runtime(tmp_path)
        archive = tmp_path / "mpv.zip"
        _flat_zip(archive, {"mpv.exe": _pe(["KERNEL32.dll", "SOMETHING.dll"])})
        data = _manifest_dict()
        data["targets"]["win32-x64"]["sha256"] = hashlib.sha256(
            archive.read_bytes()
        ).hexdigest()
        manifest = fps.parse_manifest(data)
        target = manifest.target("win32-x64")
        monkeypatch.setattr(fps, "cached_archive", lambda *a, **k: archive)
        monkeypatch.setattr(fps, "copy_license_files", lambda *a, **k: None)
        with pytest.raises(fps.PlayerSidecarError, match="SOMETHING.dll"):
            fps.install_target(
                manifest,
                target,
                dest_root=tmp_path / "player",
                cache_dir=tmp_path / "c",
                run_smoke=False,
                quiet=True,
                vc_runtime_dir=runtime,
            )
        install_dir = fps.install_dir_for(target, tmp_path / "player")
        assert not (install_dir / "installed.json").exists()

    def test_an_install_without_the_runtime_is_not_up_to_date(self, tmp_path):
        assert not fps._receipt_has_runtime({"files": []})
        assert fps._receipt_has_runtime(
            {"vc_runtime": [{"name": n} for n in fps.VC_RUNTIME_DLLS]}
        )


# ---------------------------------------------------------------------------
# Windows: the Vulkan loader (ELECTRON-C)
# ---------------------------------------------------------------------------

LOADER_IMPORTS = [*TestCheckImports.IMPORTS, "vulkan-1.dll"]
LOADER_MEMBER = "VulkanRT-1.4.309.0-Components/x64/vulkan-1.dll"
LOADER_DLL = _pe(["KERNEL32.dll"])  # a 64-bit PE: all the extraction check asks


def _loader_archive(path: Path, entries=None) -> str:
    return _flat_zip(
        path,
        entries
        or {
            LOADER_MEMBER: LOADER_DLL,
            "VulkanRT-1.4.309.0-Components/x86/vulkan-1.dll": b"MZ-32-bit",
        },
    )


def _loader_section(sha256: str = "", **overrides) -> dict:
    section = {
        "version": "1.4.309.0",
        "asset": "VulkanRT-1.4.309.0-Components.zip",
        "url": "https://example.invalid/VulkanRT.zip",
        "sha256": sha256,
        "size": 1,
        "member": "x64/vulkan-1.dll",
        "license": {
            "spdx": "Apache-2.0",
            "file": "LICENSE.Vulkan-Loader",
            "source_url": "https://github.com/KhronosGroup/Vulkan-Loader",
        },
        "targets": ["win32-x64"],
    }
    section.update(overrides)
    return section


class TestVulkanLoaderManifest:
    def test_a_manifest_without_one_has_none(self):
        assert fps.parse_manifest(_manifest_dict()).vulkan_loader is None

    def test_parses_a_pinned_loader(self):
        data = _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        loader = fps.parse_manifest(data).vulkan_loader
        assert loader is not None and loader.pinned
        assert loader.version == "1.4.309.0"
        assert loader.license_spdx == "Apache-2.0"

    def test_an_empty_sha256_is_unpinned_not_an_error(self):
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section(""))
        ).vulkan_loader
        assert loader is not None and not loader.pinned

    def test_a_malformed_sha256_is_rejected(self):
        with pytest.raises(fps.PlayerSidecarError, match="sha256"):
            fps.parse_manifest(_manifest_dict(vulkan_loader=_loader_section("xyz")))

    def test_an_asset_with_a_path_is_rejected(self):
        data = _manifest_dict(vulkan_loader=_loader_section("", asset="../x.zip"))
        with pytest.raises(fps.PlayerSidecarError, match="file name"):
            fps.parse_manifest(data)

    def test_the_repository_manifest_carries_the_loader_and_its_licence(self):
        manifest = fps.load_manifest()
        loader = manifest.vulkan_loader
        assert loader is not None
        assert loader.license_spdx == "Apache-2.0"
        assert (fps.LICENSE_DIR / loader.license_file).is_file()
        assert "win32-x64" in loader.targets
        assert loader.asset == Path(loader.url).name


class TestVulkanLoaderInstall:
    def _manifest(self, tmp_path, *, pinned=True, mpv_imports=LOADER_IMPORTS):
        mpv = tmp_path / "mpv.zip"
        _flat_zip(mpv, {"mpv.exe": _pe(mpv_imports)})
        vk = tmp_path / "VulkanRT-1.4.309.0-Components.zip"
        vk_sha = _loader_archive(vk)
        data = _manifest_dict(vulkan_loader=_loader_section(vk_sha if pinned else ""))
        data["targets"]["win32-x64"]["sha256"] = hashlib.sha256(
            mpv.read_bytes()
        ).hexdigest()
        return fps.parse_manifest(data), mpv, vk

    def _install(self, tmp_path, monkeypatch, manifest, mpv, vk, **kw):
        monkeypatch.setattr(
            fps,
            "cached_archive",
            lambda t, *a, **k: vk if t.key == "vulkan-loader" else mpv,
        )
        monkeypatch.setattr(fps, "copy_license_files", lambda *a, **k: None)
        runtime = tmp_path / "crt"
        runtime.mkdir(exist_ok=True)
        for name in fps.VC_RUNTIME_DLLS:
            (runtime / name).write_bytes(name.encode())
        return fps.install_target(
            manifest,
            manifest.target("win32-x64"),
            dest_root=tmp_path / "player",
            cache_dir=tmp_path / "c",
            run_smoke=False,
            quiet=True,
            vc_runtime_dir=runtime,
            **kw,
        )

    def test_install_ships_the_x64_dll_and_records_it(self, tmp_path, monkeypatch):
        manifest, mpv, vk = self._manifest(tmp_path)
        self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        target = manifest.target("win32-x64")
        install_dir = fps.install_dir_for(target, tmp_path / "player")
        dll = install_dir / "vulkan-1.dll"
        assert dll.read_bytes() == LOADER_DLL  # the x64 one, not the x86 one
        receipt = json.loads((install_dir / "installed.json").read_text())
        record = receipt["vulkan_loader"]
        assert record["name"] == "vulkan-1.dll"
        assert record["version"] == "1.4.309.0"
        assert record["size"] == dll.stat().st_size
        assert record["sha256"] == hashlib.sha256(LOADER_DLL).hexdigest()
        assert record["asset_sha256"] == manifest.vulkan_loader.sha256
        assert "vulkan-1.dll" in {f["path"] for f in receipt["files"]}
        fps.verify_install(target, tmp_path / "player")  # --verify-only covers it

    def test_check_imports_passes_only_because_the_loader_is_shipped(
        self, tmp_path, monkeypatch
    ):
        manifest, mpv, vk = self._manifest(tmp_path)
        binary = self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        assert "vulkan-1.dll" in fps.check_imports(binary, quiet=True)
        (binary.parent / "vulkan-1.dll").unlink()
        with pytest.raises(fps.PlayerSidecarError, match="vulkan-1.dll"):
            fps.check_imports(binary, quiet=True)

    def test_a_tampered_loader_fails_verify_only(self, tmp_path, monkeypatch):
        manifest, mpv, vk = self._manifest(tmp_path)
        self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        target = manifest.target("win32-x64")
        dll = fps.install_dir_for(target, tmp_path / "player") / "vulkan-1.dll"
        dll.write_bytes(b"\0" * dll.stat().st_size)
        with pytest.raises(fps.PlayerSidecarError, match="vulkan-1.dll"):
            fps.verify_install(target, tmp_path / "player")

    def test_an_unpinned_loader_on_a_windows_host_warns_and_check_imports_flags_it(
        self, tmp_path, monkeypatch, capsys
    ):
        manifest, mpv, vk = self._manifest(tmp_path, pinned=False)
        monkeypatch.setattr(fps, "_host_is_windows", lambda: True)
        # The install's own import check is what fails, naming the DLL.
        with pytest.raises(fps.PlayerSidecarError, match="vulkan-1.dll"):
            self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        assert "--update-vulkan-loader" in capsys.readouterr().err

    def test_an_unpinned_loader_never_replaces_a_working_install(
        self, tmp_path, monkeypatch
    ):
        manifest, mpv, vk = self._manifest(tmp_path)
        self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        target = manifest.target("win32-x64")
        install_dir = fps.install_dir_for(target, tmp_path / "player")
        before = (install_dir / "installed.json").read_text()
        # The manifest now has the loader unpinned (as before a re-pin): on a Windows host
        # the install is up to date and left alone, not rmtree'd and failed.
        data = _manifest_dict(vulkan_loader=_loader_section(""))
        data["targets"]["win32-x64"]["sha256"] = target.sha256
        unpinned = fps.parse_manifest(data)
        monkeypatch.setattr(fps, "_host_is_windows", lambda: True)
        monkeypatch.setattr(
            fps,
            "extract_target",
            lambda *a, **k: pytest.fail("a working install must not be replaced"),
        )
        fps.install_target(
            unpinned,
            unpinned.target("win32-x64"),
            dest_root=tmp_path / "player",
            cache_dir=tmp_path / "c",
            run_smoke=False,
            quiet=True,
        )
        assert (install_dir / "installed.json").read_text() == before
        assert (install_dir / "vulkan-1.dll").is_file()

    def test_a_loader_that_cannot_be_fetched_costs_no_working_install(
        self, tmp_path, monkeypatch
    ):
        manifest, mpv, vk = self._manifest(tmp_path)
        self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        target = manifest.target("win32-x64")
        install_dir = fps.install_dir_for(target, tmp_path / "player")

        def fake_cached(t, *a, **k):
            if t.key == "vulkan-loader":
                raise fps.PlayerSidecarError("LunarG is down")
            return mpv

        monkeypatch.setattr(fps, "cached_archive", fake_cached)
        with pytest.raises(fps.PlayerSidecarError, match="LunarG is down"):
            fps.install_target(
                manifest,
                target,
                dest_root=tmp_path / "player",
                cache_dir=tmp_path / "c",
                force=True,
                run_smoke=False,
                quiet=True,
            )
        assert (install_dir / "mpv.exe").is_file()
        assert (install_dir / "vulkan-1.dll").is_file()

    def test_an_unpinned_loader_warns_on_another_host(
        self, tmp_path, monkeypatch, capsys
    ):
        manifest, mpv, vk = self._manifest(
            tmp_path, pinned=False, mpv_imports=TestCheckImports.IMPORTS
        )
        self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        assert "--update-vulkan-loader" in capsys.readouterr().err
        install_dir = fps.install_dir_for(
            manifest.target("win32-x64"), tmp_path / "player"
        )
        assert not (install_dir / "vulkan-1.dll").exists()

    def test_other_targets_get_no_loader(self):
        data = _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        data["targets"]["darwin-arm64"] = {
            **data["targets"]["win32-x64"],
            "platform_dir": "mac",
        }
        manifest = fps.parse_manifest(data)
        assert fps.vulkan_loader_for(manifest, manifest.target("win32-x64"))
        assert fps.vulkan_loader_for(manifest, manifest.target("darwin-arm64")) is None

    def test_an_install_from_before_the_loader_is_not_up_to_date(self):
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        ).vulkan_loader
        assert not fps._receipt_has_vulkan({"files": []}, loader)
        record = {
            "name": "vulkan-1.dll",
            "version": loader.version,
            "asset_sha256": loader.sha256,
        }
        assert fps._receipt_has_vulkan({"vulkan_loader": record}, loader)
        assert not fps._receipt_has_vulkan(
            {"vulkan_loader": {**record, "asset_sha256": "b" * 64}}, loader
        )

    def test_a_32_bit_dll_is_refused(self, tmp_path):
        archive = tmp_path / "vk.zip"
        _loader_archive(
            archive, {LOADER_MEMBER: _pe(["KERNEL32.dll"], magic=0x10B, machine=0x14C)}
        )
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        ).vulkan_loader
        with pytest.raises(fps.PlayerSidecarError, match="64-bit"):
            fps._extract_vulkan_dll(archive, loader)

    def test_a_dll_with_a_wild_pe_offset_is_a_clean_error(self, tmp_path):
        archive = tmp_path / "vk.zip"
        bad = bytearray(b"MZ" + bytes(0x3E))
        struct.pack_into("<I", bad, 0x3C, 0xFFFFFFF0)
        _loader_archive(archive, {LOADER_MEMBER: bytes(bad)})
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        ).vulkan_loader
        with pytest.raises(fps.PlayerSidecarError, match="64-bit"):
            fps._extract_vulkan_dll(archive, loader)

    def test_the_real_lunarg_layout_picks_only_the_x64_dll(self, tmp_path):
        root = "VulkanRT-1.4.309.0-Components/"
        x64 = _pe(["KERNEL32.dll"])
        archive = tmp_path / "vk.zip"
        _loader_archive(
            archive,
            {
                root + "VulkanRT-License.txt": b"LunarG licence",
                root + "x86/vulkaninfo.exe": b"x",
                root + "x86/vulkaninfo.pdb": b"x",
                root + "x64/vulkaninfo.exe": b"x",
                root + "x64/vulkaninfo.pdb": b"x",
                root + "x86/vulkan-1.dll": _pe(machine=0x14C, magic=0x10B),
                root + "x86/vulkan-1.pdb": b"x",
                root + "x64/vulkan-1.dll": x64,
                root + "x64/vulkan-1.pdb": b"x",
            },
        )
        data = _manifest_dict(
            vulkan_loader=_loader_section(
                "a" * 64,
                dll_sha256=hashlib.sha256(x64).hexdigest(),
                runtime_license_member="VulkanRT-License.txt",
            )
        )
        loader = fps.parse_manifest(data).vulkan_loader
        assert fps._extract_vulkan_dll(archive, loader) == x64
        install = tmp_path / "install"
        install.mkdir()
        record = fps.install_vulkan_loader(loader, archive, install, quiet=True)
        assert (install / "vulkan-1.dll").read_bytes() == x64
        assert (install / "licenses" / "VulkanRT-License.txt").read_bytes() == (
            b"LunarG licence"
        )
        assert record["runtime_license"] == "VulkanRT-License.txt"

    def test_a_dll_that_differs_from_the_pinned_dll_hash_is_refused(self, tmp_path):
        archive = tmp_path / "vk.zip"
        _loader_archive(archive)
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("a" * 64, dll_sha256="b" * 64))
        ).vulkan_loader
        with pytest.raises(fps.PlayerSidecarError, match="pinned DLL"):
            fps._extract_vulkan_dll(archive, loader)

    def test_a_non_zip_archive_is_a_clean_error(self, tmp_path):
        archive = tmp_path / "vk.zip"
        archive.write_bytes(b"<html>sign in</html>")
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        ).vulkan_loader
        with pytest.raises(fps.PlayerSidecarError, match="not a zip"):
            fps._extract_vulkan_dll(archive, loader)

    def test_verify_only_checks_the_receipt_against_the_loader_pin(
        self, tmp_path, monkeypatch
    ):
        manifest, mpv, vk = self._manifest(tmp_path)
        self._install(tmp_path, monkeypatch, manifest, mpv, vk)
        target = manifest.target("win32-x64")
        loader = manifest.vulkan_loader
        receipt = fps.verify_install(
            target, tmp_path / "player", match_manifest=True, loader=loader
        )
        assert receipt["vulkan_loader"]["version"] == "1.4.309.0"
        repinned = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("c" * 64))
        ).vulkan_loader
        with pytest.raises(fps.PlayerSidecarError, match="Vulkan loader"):
            fps.verify_install(
                target, tmp_path / "player", match_manifest=True, loader=repinned
            )
        # Not asked about the manifest: the receipt alone is enough.
        fps.verify_install(target, tmp_path / "player", loader=repinned)

    def test_an_archive_without_exactly_one_match_is_refused(self, tmp_path):
        loader = fps.parse_manifest(
            _manifest_dict(vulkan_loader=_loader_section("a" * 64))
        ).vulkan_loader
        archive = tmp_path / "none.zip"
        _loader_archive(archive, {"x86/vulkan-1.dll": LOADER_DLL})
        with pytest.raises(fps.PlayerSidecarError, match="exactly one"):
            fps._extract_vulkan_dll(archive, loader)
        archive = tmp_path / "two.zip"
        _loader_archive(
            archive,
            {"a/x64/vulkan-1.dll": LOADER_DLL, "b/x64/vulkan-1.dll": LOADER_DLL},
        )
        with pytest.raises(fps.PlayerSidecarError, match="exactly one"):
            fps._extract_vulkan_dll(archive, loader)


class TestVulkanLoaderPinning:
    def _manifest_file(self, tmp_path, **section) -> Path:
        data = _manifest_dict(vulkan_loader=_loader_section("", **section))
        data["vulkan_loader"]["todo"] = "UNPINNED"
        path = tmp_path / "m.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def _serve(self, monkeypatch, archive: Path):
        payload = archive.read_bytes()
        asked = []

        def fake_download(url, dest, *, expected_sha256="", quiet=False, **_):
            asked.append(url)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payload)
            return dest

        monkeypatch.setattr(fps, "download", fake_download)
        return asked

    def test_update_fills_the_pin_and_clears_the_todo(self, tmp_path, monkeypatch):
        archive = tmp_path / "vk.zip"
        sha = _loader_archive(archive)
        path = self._manifest_file(tmp_path)
        asked = self._serve(monkeypatch, archive)
        fps.update_vulkan_loader(path, cache_dir=tmp_path / "c", quiet=True)
        written = json.loads(path.read_text())
        assert written["vulkan_loader"]["sha256"] == sha
        assert written["vulkan_loader"]["size"] == archive.stat().st_size
        assert "todo" not in written["vulkan_loader"]
        assert asked == ["https://example.invalid/VulkanRT.zip"]
        assert fps.parse_manifest(written).vulkan_loader.pinned

    def test_a_new_version_gets_the_lunarg_url(self, tmp_path, monkeypatch):
        archive = tmp_path / "vk.zip"
        _loader_archive(archive)
        path = self._manifest_file(tmp_path)
        asked = self._serve(monkeypatch, archive)
        fps.update_vulkan_loader(
            path, version="1.4.321.0", cache_dir=tmp_path / "c", quiet=True
        )
        written = json.loads(path.read_text())["vulkan_loader"]
        assert written["version"] == "1.4.321.0"
        assert written["asset"] == "VulkanRT-1.4.321.0-Components.zip"
        assert asked == [
            "https://sdk.lunarg.com/sdk/download/1.4.321.0/windows/"
            "VulkanRT-1.4.321.0-Components.zip"
        ]

    def test_an_archive_without_the_dll_is_not_pinned(self, tmp_path, monkeypatch):
        archive = tmp_path / "vk.zip"
        _loader_archive(archive, {"readme.txt": b"x"})
        path = self._manifest_file(tmp_path)
        before = path.read_text()
        self._serve(monkeypatch, archive)
        with pytest.raises(fps.PlayerSidecarError, match="exactly one"):
            fps.update_vulkan_loader(path, cache_dir=tmp_path / "c", quiet=True)
        assert path.read_text() == before

    def test_a_malformed_version_is_refused(self, tmp_path):
        path = self._manifest_file(tmp_path)
        with pytest.raises(fps.PlayerSidecarError, match="version"):
            fps.update_vulkan_loader(path, version="../evil", quiet=True)

    def test_update_manifest_keeps_the_loader_section(self):
        # update_manifest starts from the existing manifest and must not drop it
        import inspect

        assert "dict(existing)" in inspect.getsource(fps.update_manifest)

    def test_download_archives_includes_a_pinned_loader_and_honours_only(
        self, tmp_path, monkeypatch
    ):
        payload = b"vk"
        sha = hashlib.sha256(payload).hexdigest()
        data = _manifest_dict(vulkan_loader=_loader_section(sha))
        manifest = fps.parse_manifest(data)
        asked = []

        def fake_download(url, dest, *, expected_sha256="", quiet=False, **_):
            asked.append(url)
            dest.write_bytes(b"x")
            return dest

        monkeypatch.setattr(fps, "download", fake_download)
        fps.download_archives(manifest, tmp_path / "all", quiet=True)
        assert asked == [
            "https://example.invalid/mpv.zip",
            "https://example.invalid/VulkanRT.zip",
        ]
        asked.clear()
        fps.download_archives(
            manifest,
            tmp_path / "one",
            quiet=True,
            only=["VulkanRT-1.4.309.0-Components.zip"],
        )
        assert asked == ["https://example.invalid/VulkanRT.zip"]


class TestVulkanLoaderDownloads:
    PAYLOAD = b"loader zip bytes"

    @staticmethod
    def _response(payload: bytes):
        class _Response(io.BytesIO):
            headers = {"Content-Length": str(len(payload))}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return _Response(payload)

    def _serve(self, monkeypatch, routes: dict):
        asked = []

        def fake_urlopen(url, timeout=0):
            asked.append(url)
            result = routes[url]
            if isinstance(result, int):
                raise urllib.error.HTTPError(
                    url, result, "err", email.message.Message(), None
                )
            return self._response(result)

        monkeypatch.setattr(fps, "_urlopen", fake_urlopen)
        return asked

    def _loader(self):
        sha = hashlib.sha256(self.PAYLOAD).hexdigest()
        data = _manifest_dict(vulkan_loader=_loader_section(sha))
        return fps.parse_manifest(data).vulkan_loader

    def test_the_default_url_has_no_x64_in_its_name(self):
        assert fps.VULKAN_LOADER_URL.format(version="1.4.309.0") == (
            "https://sdk.lunarg.com/sdk/download/1.4.309.0/windows/"
            "VulkanRT-1.4.309.0-Components.zip"
        )

    def test_the_loader_has_its_own_mirror_release(self):
        assert fps.mirror_url("1.4.309.0", "a.zip", fps.VULKAN_MIRROR_PREFIX) == (
            "https://github.com/stuchain/CuePoint/releases/download/"
            "sidecar-vulkan-1.4.309.0/a.zip"
        )

    def test_the_loader_mirror_is_tried_first_by_the_loader_version(
        self, tmp_path, monkeypatch
    ):
        loader = self._loader()
        mirror = fps.mirror_url(loader.version, loader.asset, "sidecar-vulkan")
        asked = self._serve(monkeypatch, {mirror: self.PAYLOAD})
        got = fps.fetch_vulkan_loader_archive(loader, cache_dir=tmp_path, quiet=True)
        assert got.read_bytes() == self.PAYLOAD
        assert asked == [mirror]

    def test_a_mirror_copy_that_mismatches_the_pin_falls_back_to_upstream(
        self, tmp_path, monkeypatch
    ):
        loader = self._loader()
        mirror = fps.mirror_url(loader.version, loader.asset, "sidecar-vulkan")
        asked = self._serve(monkeypatch, {mirror: b"stale", loader.url: self.PAYLOAD})
        got = fps.fetch_vulkan_loader_archive(loader, cache_dir=tmp_path, quiet=True)
        assert got.read_bytes() == self.PAYLOAD
        assert asked == [mirror, loader.url]

    def test_an_upstream_mismatch_still_fails_and_gives_loader_advice(
        self, tmp_path, monkeypatch
    ):
        loader = self._loader()
        mirror = fps.mirror_url(loader.version, loader.asset, "sidecar-vulkan")
        self._serve(monkeypatch, {mirror: 404, loader.url: b"wrong"})
        with pytest.raises(fps.ChecksumMismatchError) as excinfo:
            fps.fetch_vulkan_loader_archive(loader, cache_dir=tmp_path, quiet=True)
        assert "--update-vulkan-loader" in str(excinfo.value)
        assert "--update-manifest" not in str(excinfo.value)

    def test_a_404_gives_loader_advice_not_mpv_advice(self, tmp_path, monkeypatch):
        loader = self._loader()
        mirror = fps.mirror_url(loader.version, loader.asset, "sidecar-vulkan")
        self._serve(monkeypatch, {mirror: 404, loader.url: 404})
        with pytest.raises(fps.AssetRotatedError) as excinfo:
            fps.fetch_vulkan_loader_archive(loader, cache_dir=tmp_path, quiet=True)
        text = str(excinfo.value)
        assert "--update-vulkan-loader" in text
        assert "--update-manifest" not in text
        assert "git-release" not in text

    def test_an_mpv_404_keeps_the_mpv_advice(self, tmp_path, monkeypatch):
        self._serve(monkeypatch, {"https://example.invalid/mpv.zip": 404})
        with pytest.raises(fps.AssetRotatedError, match="--update-manifest"):
            fps.download("https://example.invalid/mpv.zip", tmp_path / "x", quiet=True)

    def test_update_retries_with_human_true_when_lunarg_serves_html(
        self, tmp_path, monkeypatch
    ):
        archive = tmp_path / "vk.zip"
        _loader_archive(archive)
        url = "https://example.invalid/VulkanRT.zip"
        asked = self._serve(
            monkeypatch,
            {
                url: b"<html>click here</html>",
                url + "?Human=true": archive.read_bytes(),
            },
        )
        data = _manifest_dict(vulkan_loader=_loader_section(""))
        path = tmp_path / "m.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        fps.update_vulkan_loader(path, cache_dir=tmp_path / "c", quiet=True)
        assert asked == [url, url + "?Human=true"]
        written = json.loads(path.read_text())["vulkan_loader"]
        assert written["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
        assert written["dll_sha256"] == hashlib.sha256(LOADER_DLL).hexdigest()
        assert written["dll_size"] == len(LOADER_DLL)

    def test_update_refuses_what_is_never_a_zip(self, tmp_path, monkeypatch):
        url = "https://example.invalid/VulkanRT.zip"
        self._serve(monkeypatch, {url: b"<html/>", url + "?Human=true": b"<html/>"})
        data = _manifest_dict(vulkan_loader=_loader_section(""))
        path = tmp_path / "m.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        before = path.read_text()
        with pytest.raises(fps.PlayerSidecarError, match="zip"):
            fps.update_vulkan_loader(path, cache_dir=tmp_path / "c", quiet=True)
        assert path.read_text() == before

    def test_download_archives_keeps_the_mpv_archives_when_the_loader_fails(
        self, tmp_path, monkeypatch
    ):
        loader_sha = hashlib.sha256(b"vk").hexdigest()
        data = _manifest_dict(vulkan_loader=_loader_section(loader_sha))
        manifest = fps.parse_manifest(data)

        def fake_download(url, dest, *, expected_sha256="", quiet=False, **_):
            if "VulkanRT" in url:
                raise fps.PlayerSidecarError("LunarG is down")
            dest.write_bytes(b"mpv")
            return dest

        monkeypatch.setattr(fps, "download", fake_download)
        with pytest.raises(fps.PlayerSidecarError, match="LunarG is down"):
            fps.download_archives(manifest, tmp_path / "out", quiet=True)
        assert (tmp_path / "out" / "mpv.zip").read_bytes() == b"mpv"
