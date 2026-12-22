"""T1 and T2: what a tag save does to the rest of a real file.

Each test builds a real audio file with ffmpeg + mutagen, saves tags through the
product writer (``tag_writer.write_key_comment_year_to_file``, the only forward
writer the Save-to-files job uses) and, where relevant, undoes the save through
``tag_fields.restore_tag_fields`` (the undo path).
"""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from cuepoint.data.tag_fields import (
    FORMAT_ID3,
    embed_front_cover,
    picture_hash,
    predicted_value,
    read_tag_fields,
    remove_picture,
    restore_tag_fields,
)
from cuepoint.data.tag_writer import write_key_comment_year_to_file

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _ffmpeg(out: Path, *codec: str) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            *codec,
            str(out),
        ],
        check=True,
    )


def _syncsafe(n: int) -> bytes:
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _raw_v23_frame(frame_id: bytes, body: bytes) -> bytes:
    return frame_id + struct.pack(">I", len(body)) + b"\x00\x00" + body


_PICTURE = b"\xff\xd8x\xff\xd9"


def _v23_mp3(path: Path, picture: bool = True) -> None:
    """An MP3 with an ID3v2.3 tag as iTunes/foobar/MusicMatch leave them.

    Besides frames mutagen knows (Serato GEOB, Traktor PRIV, APIC, TXXX), it
    holds a v2.3 RVAD (relative volume adjustment) and two frames mutagen does
    not know: RGAD (replay-gain adjustment, foobar/Winamp) and XSOP (the v2.3
    artist sort order iTunes and MusicBrainz write).
    """
    from mutagen.id3 import APIC, GEOB, ID3, PRIV, TDAT, TIT2, TKEY, TXXX, TYER

    _ffmpeg(path, "-c:a", "libmp3lame", "-id3v2_version", "0", "-write_id3v1", "0")
    tags = ID3()
    tags.add(TIT2(encoding=1, text=["Title"]))
    tags.add(TYER(encoding=0, text=["2019"]))
    tags.add(TDAT(encoding=0, text=["0405"]))
    tags.add(TKEY(encoding=0, text=["Am"]))
    tags.add(
        GEOB(
            encoding=0,
            mime="application/octet-stream",
            filename="",
            desc="Serato Markers2",
            data=b"SERATO" * 8,
        )
    )
    tags.add(PRIV(owner="TRAKTOR4", data=b"TRAKTOR" * 8))
    tags.add(TXXX(encoding=1, desc="REPLAYGAIN_TRACK_GAIN", text=["-6.5 dB"]))
    if picture:
        tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="", data=_PICTURE))
    tags.save(str(path), v2_version=3)
    data = path.read_bytes()
    size = 0
    for byte in data[6:10]:
        size = (size << 7) | byte
    body = data[10 : 10 + size].rstrip(b"\x00")
    body += _raw_v23_frame(b"RGAD", b"\x00\x00\x00\x00\x2a\x1e\x00\x00")
    body += _raw_v23_frame(b"XSOP", b"\x00Artist, The")
    body += _raw_v23_frame(b"RVAD", b"\x03\x10\x00\x80\x00\x80")
    body += b"\x00" * 64
    path.write_bytes(data[:6] + _syncsafe(len(body)) + body + data[10 + size :])


def _frame_ids(path: Path) -> set:
    from mutagen.id3 import ID3

    tags = ID3(str(path), translate=False)  # as stored, not upgraded on read
    ids = {key[:4] for key in tags.keys()}
    ids |= {bytes(raw[:4]).decode("ascii") for raw in tags.unknown_frames}
    # A v2.3 date (TYER/TDAT/TIME) becoming a v2.4 TDRC is a translation, not a loss.
    return ids - {"TYER", "TDAT", "TIME", "TDRC"}


def test_key_save_keeps_v23_frames_mutagen_does_not_know(tmp_path):
    """T1: saving only the Key into a v2.3 MP3 must not drop unrelated frames."""
    path = tmp_path / "v23.mp3"
    _v23_mp3(path)
    before = _frame_ids(path)
    assert {"RGAD", "XSOP", "RVAD", "GEOB", "PRIV"} <= before

    status, error = write_key_comment_year_to_file(str(path), "8A", None, None)
    assert status == "OK", error

    after = _frame_ids(path)
    lost = sorted(before - after)
    assert lost == [], f"a Key-only save dropped frames {lost}"


def test_undo_after_key_save_gives_back_the_v23_file(tmp_path):
    """T1 (undo half): Undo restores the Key but not the frames the save dropped."""
    from mutagen.id3 import ID3

    path = tmp_path / "v23.mp3"
    _v23_mp3(path)
    before = _frame_ids(path)
    snapshot = read_tag_fields(str(path))
    assert write_key_comment_year_to_file(str(path), "8A", None, None)[0] == "OK"

    restore_tag_fields(str(path), {"key": snapshot.value("key")})

    assert ID3(str(path)).version == (2, 3, 0), "undo left the file as ID3v2.4"
    assert sorted(before - _frame_ids(path)) == []


def test_same_year_save_keeps_full_release_date_mp3(tmp_path):
    """T2: writing year 2019 into a file dated 2019-05-04 must not cut the date.

    The MP4 writer keeps a full date in the same year on purpose
    (``tag_writer._write_mp4``: "A full date in the same year is more than the
    year says: keep it"); the ID3 and FLAC/Vorbis writers replace it.
    """
    from mutagen.id3 import ID3

    path = tmp_path / "v23.mp3"
    _v23_mp3(path)
    assert str(ID3(str(path))["TDRC"].text[0]) == "2019-05-04"

    assert write_key_comment_year_to_file(str(path), None, None, "2019")[0] == "OK"

    assert str(ID3(str(path))["TDRC"].text[0]) == "2019-05-04"


def test_same_year_save_keeps_full_release_date_flac(tmp_path):
    """T2 (FLAC): DATE=2019-05-04 becomes DATE=2019 for the same year."""
    from mutagen.flac import FLAC

    path = tmp_path / "a.flac"
    _ffmpeg(path)
    audio = FLAC(str(path))
    audio["DATE"] = ["2019-05-04"]
    audio.save()

    assert write_key_comment_year_to_file(str(path), None, None, "2019")[0] == "OK"

    assert FLAC(str(path))["DATE"] == ["2019-05-04"]


def test_preview_does_not_plan_a_year_write_that_only_cuts_the_date():
    """T2 (service): the preview counts it as a change to make."""
    before = {"TDRC": ["2019-05-04"]}
    after = predicted_value(FORMAT_ID3, "year", "2019", before)
    assert after == before, f"preview plans {before} -> {after} for the same year"


def _stored(path: Path):
    """The tag exactly as the file holds it, not upgraded on read."""
    from mutagen.id3 import ID3

    return ID3(str(path), translate=False)


def _assert_v23_date_and_rvad(path: Path) -> None:
    tags = _stored(path)
    assert tags.version == (2, 3, 0)
    assert "TDRC" not in tags, "a v2.4 date frame was left in a v2.3 tag"
    assert [str(t) for t in tags["TYER"].text] == ["2019"]
    assert [str(t) for t in tags["TDAT"].text] == ["0405"]
    assert "RVAD" in _frame_ids(path)


def test_undo_after_year_save_gives_back_the_v23_date_frames(tmp_path):
    """T1: Undo must write TYER and TDAT again, not a TDRC v2.3 readers ignore."""
    path = tmp_path / "v23.mp3"
    _v23_mp3(path)
    snapshot = read_tag_fields(str(path))
    assert write_key_comment_year_to_file(str(path), None, None, "2021")[0] == "OK"

    restore_tag_fields(str(path), {"year": snapshot.value("year")})

    _assert_v23_date_and_rvad(path)


def test_removing_the_cover_keeps_the_v23_date_frames(tmp_path):
    path = tmp_path / "v23.mp3"
    _v23_mp3(path)

    assert remove_picture(str(path), picture_hash(_PICTURE)) is True

    _assert_v23_date_and_rvad(path)


def test_embedding_a_cover_keeps_the_v23_date_frames(tmp_path):
    path = tmp_path / "v23.mp3"
    _v23_mp3(path, picture=False)

    embed_front_cover(str(path), _PICTURE, 1, 1)

    _assert_v23_date_and_rvad(path)


def test_undo_keeps_a_v24_sort_frame_a_v23_file_already_held(tmp_path):
    """iTunes writes TSOP into v2.3 tags; converting the date must not drop it."""
    from mutagen.id3 import TSOP

    path = tmp_path / "v23.mp3"
    _v23_mp3(path)
    tags = _stored(path)
    tags.add(TSOP(encoding=0, text=["Artist, The"]))
    tags.save(str(path), v2_version=3)
    snapshot = read_tag_fields(str(path))

    restore_tag_fields(str(path), {"year": snapshot.value("year")})

    assert [str(t) for t in _stored(path)["TSOP"].text] == ["Artist, The"]


def _v22_mp3(path: Path) -> None:
    """An MP3 with an ID3v2.2 tag (three-letter frames): title and year."""
    _ffmpeg(path, "-c:a", "libmp3lame", "-id3v2_version", "0", "-write_id3v1", "0")
    body = b""
    for name, text in ((b"TT2", b"Title"), (b"TYE", b"2019")):
        payload = b"\x00" + text
        body += name + len(payload).to_bytes(3, "big") + payload
    header = b"ID3\x02\x00\x00" + _syncsafe(len(body))
    path.write_bytes(header + body + path.read_bytes())


def _assert_v24_date(path: Path) -> None:
    tags = _stored(path)
    assert tags.version == (2, 4, 0)
    assert "TYER" not in tags, "a v2.3 date frame was left in a v2.4 tag"
    assert str(tags["TDRC"].text[0]) == "2019"


@pytest.mark.parametrize("year", [None, "2019"])
def test_saving_into_a_v22_file_leaves_no_v23_year_in_the_v24_tag(tmp_path, year):
    path = tmp_path / "v22.mp3"
    _v22_mp3(path)

    assert write_key_comment_year_to_file(str(path), "8A", None, year)[0] == "OK"

    _assert_v24_date(path)


def test_undo_on_a_v22_file_leaves_no_v23_year_in_the_v24_tag(tmp_path):
    path = tmp_path / "v22.mp3"
    _v22_mp3(path)

    restore_tag_fields(str(path), {"key": None, "genre": {"TCON": ["House"]}})

    _assert_v24_date(path)


def test_a_cover_on_a_v22_file_leaves_no_v23_year_in_the_v24_tag(tmp_path):
    path = tmp_path / "v22.mp3"
    _v22_mp3(path)

    embed_front_cover(str(path), _PICTURE, 1, 1)

    _assert_v24_date(path)
