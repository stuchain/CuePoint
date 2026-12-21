"""Parsers for Beatport v4 catalog responses (DISCOVER-01).

Every catalog response is untrusted input. These functions read one
documented shape each — see ``src/tests/fixtures/beatport_v4/README.md`` for
where each shape comes from — keep every id Discover needs, bound every string
and list they keep, and answer None for anything they cannot use rather than
guessing. Nothing here does I/O; :class:`~cuepoint.services.beatport_api.BeatportApi`
makes the requests.

inCrate's parsers, which tried several nestings for each answer, retired with
it in DISCOVER-12. Nothing here guesses a nesting.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from cuepoint.models.beatport_cache import ENTITY_ARTIST, ENTITY_LABEL
from cuepoint.services.beatport_api_models import (
    CatalogArtist,
    CatalogChart,
    CatalogLabel,
    CatalogTrack,
    Genre,
)
from cuepoint.services.override_values import NOTATION_CLASSIC, format_key, parse_key

#: Longest string kept from a catalog response.
MAX_TEXT_LENGTH = 500
#: Most artists (or remixers) kept on one track.
MAX_CREDITS = 50

BEATPORT_WEB_BASE = "https://www.beatport.com"
BEATPORT_WEB_TRACK_BASE = f"{BEATPORT_WEB_BASE}/track"
BEATPORT_WEB_CHART_BASE = f"{BEATPORT_WEB_BASE}/chart"

_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def catalog_text(value: Any) -> str:
    """A catalog string, stripped and bounded; anything else is empty."""
    if not isinstance(value, str):
        return ""
    return value.strip()[:MAX_TEXT_LENGTH]


def _optional_text(value: Any) -> Optional[str]:
    return catalog_text(value) or None


def positive_id(value: Any) -> Optional[int]:
    """A catalog id: a positive integer, or the digits of one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _iso_date(value: Any) -> Optional[str]:
    """``YYYY-MM-DD`` from a date or datetime string, or None."""
    match = _ISO_DATE_RE.match(catalog_text(value))
    return match.group(1) if match else None


def catalog_date(value: Any) -> Optional[str]:
    """``YYYY-MM-DD`` from a date or datetime a Beatport answer states, or None."""
    return _iso_date(value)


def _bpm(value: Any) -> Optional[float]:
    """A tempo Beatport stated, or None for a missing or impossible one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    tempo = float(value)
    if not 0 < tempo < 1000:
        return None
    return tempo


def _object(value: Any) -> Dict[str, Any]:
    """``value`` when it is a JSON object, otherwise an empty one."""
    return value if isinstance(value, dict) else {}


def catalog_key(value: Any) -> Optional[str]:
    """Beatport's key object in classic notation, or None.

    The Camelot number and letter are read first, being structured; the
    display name ("Eb Minor", "F# Major") is the fallback. Both go through
    :func:`parse_key`, the one reader of key spellings in CuePoint.
    """
    key = _object(value)
    number = key.get("camelot_number")
    letter = catalog_text(key.get("camelot_letter"))
    parsed = None
    if isinstance(number, int) and not isinstance(number, bool) and letter:
        parsed = parse_key(f"{number}{letter}")
    if parsed is None:
        name = catalog_text(key.get("name"))
        parsed = parse_key(name) if name else None
    if parsed is None:
        return None
    return format_key(parsed[0], parsed[1], NOTATION_CLASSIC)


def catalog_image(value: Any) -> Optional[str]:
    """The picture a catalog object names, or None.

    Beatport's ``image`` object carries ``dynamic_uri`` (a template with
    ``{w}x{h}``) and ``uri`` (a fixed size). Either is kept as given when it is
    on Beatport's own artwork hosts; the size is filled in where it is fetched.
    Not every response was recorded with an ``image`` (the recordings predate
    this reader), so a missing or foreign one is simply None, never a guess.
    """
    from cuepoint.data.beatport import is_beatport_artwork_url

    image = _object(value)
    for key in ("dynamic_uri", "uri"):
        text = image.get(key)
        if isinstance(text, str) and text.strip() and is_beatport_artwork_url(text):
            return text.strip()
    return None


def entity_image(kind: str, beatport_id: int, tracks: Iterable[Any]) -> Optional[str]:
    """The picture an artist or a label carries on tracks that name them, or None.

    An artist's is the first credit (artists, then remixers) whose id matches and
    that has one. A label's is the first track whose ``label_id`` matches and
    whose release carried the label's picture. Beatport's listings carry these
    for free, so a page that already read a listing keeps them without a request.
    """
    if kind == ENTITY_ARTIST:
        for track in tracks:
            for credit in (*track.artists, *track.remixers):
                if credit.id == beatport_id and credit.image_url:
                    return str(credit.image_url)
        return None
    if kind == ENTITY_LABEL:
        for track in tracks:
            if track.label_id == beatport_id and track.label_image_url:
                return str(track.label_image_url)
        return None
    raise ValueError("kind is artist or label")


def parse_catalog_artist(obj: Any) -> Optional[CatalogArtist]:
    """A ``catalog/artists/{id}/`` object, or an artist on a track."""
    artist = _object(obj)
    artist_id = positive_id(artist.get("id"))
    name = catalog_text(artist.get("name"))
    if artist_id is None or not name:
        return None
    return CatalogArtist(
        id=artist_id, name=name, image_url=catalog_image(artist.get("image"))
    )


def parse_catalog_label(obj: Any) -> Optional[CatalogLabel]:
    """A ``catalog/labels/{id}/`` object, or the label on a release."""
    label = _object(obj)
    label_id = positive_id(label.get("id"))
    name = catalog_text(label.get("name"))
    if label_id is None or not name:
        return None
    return CatalogLabel(
        id=label_id, name=name, image_url=catalog_image(label.get("image"))
    )


def _catalog_artists(value: Any) -> Tuple[CatalogArtist, ...]:
    if not isinstance(value, list):
        return ()
    found = (parse_catalog_artist(item) for item in value[:MAX_CREDITS])
    return tuple(artist for artist in found if artist is not None)


def track_web_url(track_id: int, slug: Any = None) -> str:
    """The www.beatport.com page of a track.

    A slug that is not plain lowercase words and hyphens is replaced by
    ``t``: the page is found by its id, and the slug is only decoration.
    """
    slug_text = catalog_text(slug).lower()
    slug_part = slug_text if _SLUG_RE.match(slug_text) else "t"
    return f"{BEATPORT_WEB_TRACK_BASE}/{slug_part}/{int(track_id)}"


def parse_catalog_track(obj: Any) -> Optional[CatalogTrack]:
    """A ``catalog/tracks/{id}/`` object, or one item of a track listing.

    None when it has no usable id or name. Every other field may be missing
    and is then None, never a guess. The label is the release's; the date is
    the store's release date, falling back to the publish date.
    """
    track = _object(obj)
    track_id = positive_id(track.get("id"))
    title = catalog_text(track.get("name"))
    if track_id is None or not title:
        return None
    release = _object(track.get("release"))
    label = parse_catalog_label(release.get("label"))
    genre = _object(track.get("genre"))
    return CatalogTrack(
        id=track_id,
        title=title,
        mix_name=catalog_text(track.get("mix_name")),
        url=track_web_url(track_id, track.get("slug")),
        artists=_catalog_artists(track.get("artists")),
        remixers=_catalog_artists(track.get("remixers")),
        label_id=label.id if label else None,
        label_name=label.name if label else None,
        release_id=positive_id(release.get("id")),
        release_name=_optional_text(release.get("name")),
        release_date=_iso_date(track.get("new_release_date"))
        or _iso_date(track.get("publish_date")),
        bpm=_bpm(track.get("bpm")),
        key=catalog_key(track.get("key")),
        genre_id=positive_id(genre.get("id")),
        genre_name=_optional_text(genre.get("name")),
        sample_url=_sample_url(track.get("sample_url")),
        label_image_url=label.image_url if label else None,
        release_image_url=catalog_image(release.get("image")),
    )


def _sample_url(value: Any) -> Optional[str]:
    """A track's preview URL when it is on Beatport's sample host, else None."""
    from cuepoint.data.beatport import is_beatport_media_url

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    return text if is_beatport_media_url(text) else None


def page_items(data: Any) -> Tuple[List[Dict[str, Any]], bool]:
    """The items of one page of a v4 listing, and whether another follows.

    The shape is ``{"count", "next", "previous", "page", "per_page",
    "results"}``; ``next`` is null on the last page. ``page`` is not read: it
    is a string such as ``"1/4"``, and ``next`` says everything needed.
    """
    page = _object(data)
    results = page.get("results")
    if not isinstance(results, list):
        return [], False
    items = [item for item in results if isinstance(item, dict)]
    return items, bool(page.get("next"))


def chart_owner_name(obj: Any) -> str:
    """The name of a v4 chart's curator, from its ``person`` object.

    The *account* that published it. For a chart an artist made, that is the
    artist's account and can be named differently from the artist — recorded:
    DJEFF's chart is owned by "OFFICIALDJEFFMUSIC" — so :func:`chart_artist`
    comes first wherever a chart is matched to an artist.
    """
    return catalog_text(_object(_object(obj).get("person")).get("owner_name"))


def chart_artist(obj: Any) -> Optional[CatalogArtist]:
    """The Beatport artist a v4 chart belongs to, or ``None``.

    Recorded against the live API (DISCOVER-01's spike): a chart carries
    ``artist: {id, name, slug}`` when a Beatport artist made it, and ``null``
    when an ordinary account did. It is the one field that ties a chart to an
    artist by id — ``person.id`` is an account id (769449 for the artist
    1190547), and ``catalog/charts/`` ignores an ``artist_id`` filter.
    """
    return parse_catalog_artist(_object(obj).get("artist"))


def chart_publish_date(obj: Any) -> str:
    """A v4 chart's publish date, ``YYYY-MM-DD``, or ``""``.

    v4 calls it ``publish_date`` (recorded); ``published_date`` and
    ``published`` are the names the older parsers guessed.
    """
    chart = _object(obj)
    for key in ("publish_date", "published_date", "published"):
        value = _iso_date(chart.get(key))
        if value:
            return value
    return ""


def chart_web_url(chart_id: int, slug: Any = None) -> str:
    """The www.beatport.com page of a chart, built as :func:`track_web_url` is."""
    slug_text = catalog_text(slug).lower()
    slug_part = slug_text if _SLUG_RE.match(slug_text) else "t"
    return f"{BEATPORT_WEB_CHART_BASE}/{slug_part}/{int(chart_id)}"


def parse_catalog_genre(obj: Any) -> Optional[Genre]:
    """One item of ``catalog/genres/``, or None when it has no id or name.

    Not in DISCOVER-01's recording; the listing is read as every v4 listing
    is (:func:`page_items`), with ``id``, ``name`` and ``slug``. A slug that
    is not one is dropped rather than kept, since nothing needs it to be
    present and a page might build a link from it.
    """
    genre = _object(obj)
    genre_id = positive_id(genre.get("id"))
    name = catalog_text(genre.get("name"))
    if genre_id is None or not name:
        return None
    slug = catalog_text(genre.get("slug")).lower()
    return Genre(id=genre_id, name=name, slug=slug if _SLUG_RE.match(slug) else "")


def _genre_ids(value: Any) -> Tuple[int, ...]:
    if not isinstance(value, list):
        return ()
    found: List[int] = []
    for item in value[:MAX_CREDITS]:
        genre_id = positive_id(_object(item).get("id"))
        if genre_id is not None and genre_id not in found:
            found.append(genre_id)
    return tuple(found)


def parse_catalog_chart(obj: Any) -> Optional[CatalogChart]:
    """One item of ``catalog/charts/``, or a ``catalog/charts/{id}/`` object.

    None when it has no usable id or name. The shape is the recorded one
    (DISCOVER-01): ``artist`` for a chart an artist made, ``person.owner_name``
    for the account, ``publish_date``, ``genres`` as a list of objects, and
    ``slug``.
    """
    chart = _object(obj)
    chart_id = positive_id(chart.get("id"))
    name = catalog_text(chart.get("name"))
    if chart_id is None or not name:
        return None
    count = chart.get("track_count")
    track_count = (
        count
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0
        else None
    )
    return CatalogChart(
        id=chart_id,
        name=name,
        url=chart_web_url(chart_id, chart.get("slug")),
        publish_date=chart_publish_date(chart) or None,
        artist=chart_artist(chart),
        owner_name=chart_owner_name(chart) or None,
        genre_ids=_genre_ids(chart.get("genres")),
        track_count=track_count,
        image_url=catalog_image(chart.get("image")),
    )
