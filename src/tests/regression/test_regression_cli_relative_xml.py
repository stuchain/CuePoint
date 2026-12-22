"""X3: a relative --xml is looked up where the command was run, not in the CuePoint folder."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

XML = (
    '<?xml version="1.0"?><DJ_PLAYLISTS><COLLECTION Entries="1">'
    '<TRACK TrackID="1" Name="A" Artist="B" Location="file://localhost/x.mp3"/>'
    '</COLLECTION><PLAYLISTS><NODE Type="0" Name="ROOT">'
    '<NODE Name="P" Type="1" KeyType="0" Entries="1"><TRACK Key="1"/></NODE>'
    "</NODE></PLAYLISTS></DJ_PLAYLISTS>"
)


def test_a_relative_xml_path_is_found_from_the_callers_folder(tmp_path):
    (tmp_path / "c.xml").write_text(XML, encoding="utf-8")
    env = dict(os.environ, CUEPOINT_HOME=str(tmp_path / "home"))
    done = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--xml", "c.xml", "--playlist", "Nope"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = done.stdout + done.stderr
    # The file was found, so the complaint is about the playlist, not the XML.
    assert "Playlist Not Found" in out, out[-600:]
    assert "XML file not found" not in out
    assert done.returncode != 0


def test_the_run_is_given_an_absolute_xml_path(tmp_path):
    """A checkpoint stores the path it is given, so it must not be relative."""
    (tmp_path / "c.xml").write_text(XML, encoding="utf-8")
    env = dict(os.environ, CUEPOINT_HOME=str(tmp_path / "home"))
    script = (
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT / 'src')!r})\n"
        "from cuepoint.cli.cli_processor import CLIProcessor\n"
        "CLIProcessor.process_playlist = lambda self, **kw: print('XML=' + kw['xml_path'])\n"
        "from main import main\n"
        "main()\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script, "--xml", "c.xml", "--playlist", "P"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = done.stdout + done.stderr
    assert f"XML={tmp_path.resolve() / 'c.xml'}" in out, out[-600:]
