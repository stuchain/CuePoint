"""Unit tests for BeatportApi (high-level)."""

from unittest.mock import Mock

from cuepoint.services.beatport_api import BeatportApi
from cuepoint.services.beatport_api_client import BeatportApiClient


class TestBeatportApiSearchLabel:
    """Test search_label_by_name."""

    def test_search_label_by_name_returns_id(self):
        """search_label_by_name returns first match id."""
        client = Mock(spec=BeatportApiClient)
        client.get.return_value = [{"id": 42, "name": "Defected"}]
        api = BeatportApi(client, cache_service=None)
        out = api.search_label_by_name("Defected")
        assert out == 42

    def test_search_label_by_name_not_found_returns_none(self):
        """search_label_by_name returns None when no match."""
        client = Mock(spec=BeatportApiClient)
        client.get.return_value = []
        api = BeatportApi(client, cache_service=None)
        assert api.search_label_by_name("Nonexistent") is None

    def test_search_label_empty_name_returns_none(self):
        """search_label_by_name with empty name returns None."""
        client = Mock(spec=BeatportApiClient)
        api = BeatportApi(client, cache_service=None)
        assert api.search_label_by_name("") is None
        assert api.search_label_by_name("   ") is None


# ------------------------------------------------------------ Z2: paging by publish date


class _PublishSortedClient:
    """Honours order_by=-publish_date and per_page; ignores the date filter."""

    access_token = "token"

    def __init__(self, items, honour_filter=True):
        self.items = items
        self.honour_filter = honour_filter
        self.pages = []

    def get(self, path, params=None, **_):
        params = params or {}
        rows = list(self.items)
        if self.honour_filter:
            first, last = str(params["publish_date"]).split(":")
            rows = [t for t in rows if first <= t["publish_date"] <= last]
        rows.sort(key=lambda t: (t["publish_date"], t["id"]), reverse=True)
        per, page = int(params["per_page"]), int(params["page"])
        self.pages.append(page)
        return {
            "count": len(rows),
            "next": "x" if page * per < len(rows) else None,
            "results": rows[(page - 1) * per : page * per],
        }


def _dated_track(tid, published, released):
    return {
        "id": tid,
        "name": f"Track {tid}",
        "mix_name": "Original Mix",
        "slug": f"track-{tid}",
        "artists": [{"id": 1, "name": "Artist"}],
        "remixers": [],
        "release": {"id": tid, "name": "R", "label": {"id": 900, "name": "L"}},
        "genre": {"id": 5, "name": "House"},
        "publish_date": published,
        "new_release_date": released,
    }


def test_back_catalogue_published_in_the_window_does_not_hide_a_later_release():
    from datetime import date

    items = [_dated_track(1000 + i, "2026-12-15", "2015-06-01") for i in range(100)]
    items.append(_dated_track(7, "2026-12-12", "2026-12-18"))
    client = _PublishSortedClient(items)
    found = BeatportApi(client).label_tracks(900, date(2026, 12, 1), date(2026, 12, 19))
    assert [t.id for t in found] == [7]


def test_paging_still_stops_at_the_first_page_published_before_the_window():
    from datetime import date

    items = [_dated_track(1000 + i, "2026-11-01", "2026-11-01") for i in range(300)]
    client = _PublishSortedClient(items, honour_filter=False)
    found = BeatportApi(client).label_tracks(900, date(2026, 12, 1), date(2026, 12, 19))
    assert found == []
    assert client.pages == [1]
