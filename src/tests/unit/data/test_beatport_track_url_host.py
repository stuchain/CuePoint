"""K1: only a link on Beatport's own host is a Beatport track, and only that is fetched."""

from __future__ import annotations

from unittest import mock

import pytest
import requests

from cuepoint.data import beatport, search_health


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/beatport.com/track/song/123",
        "https://evil.example/?u=https://www.beatport.com/track/song/123",
        "http://notbeatport.com/track/song/123",
        "https://beatport.com.evil.example/track/song/123",
        "http://127.0.0.1:8080/beatport.com/track/a/1",
        "ftp://www.beatport.com/track/a/1",
        "https://www.beatport.com/release/a/1",
        "https://www.beatport.com/track/a/notanumber",
    ],
)
def test_off_host_or_off_shape_url_is_not_a_track_url(url):
    assert beatport.is_track_url(url) is False


@pytest.mark.parametrize(
    "url",
    [
        "https://www.beatport.com/track/song/123",
        "http://beatport.com/track/song/123",
        "https://embed.beatport.com/track/song/123",
        "https://www.beatport.com/de/track/song/123",
    ],
)
def test_beatport_track_urls_are_still_track_urls(url):
    assert beatport.is_track_url(url) is True


def test_parse_track_page_does_not_fetch_off_beatport_host():
    with mock.patch.object(beatport, "request_html", return_value=None) as fetch:
        beatport.parse_track_page("https://evil.example/beatport.com/track/song/123")
    fetch.assert_not_called()


def test_a_redirect_that_leaves_beatport_is_not_read(monkeypatch):
    class Answer:
        status_code = 200
        url = "https://evil.example/landing"
        headers: dict = {}
        content = b"<html><h1>Not Beatport</h1></html>"
        text = "<html><h1>Not Beatport</h1></html>"

    class Session:
        headers: dict = {}

        def get(self, *args, **kwargs):
            return Answer()

    monkeypatch.setattr(beatport, "SESSION", Session())
    monkeypatch.setattr(beatport.time, "sleep", lambda s: None)
    assert beatport.request_html("https://www.beatport.com/track/a/1") is None


class _Answering:
    """A session that gives one answer to every GET and remembers what was asked."""

    headers: dict = {}

    def __init__(self, status: int = 200, final: str = ""):
        self.status, self.final, self.asked = status, final, []

    def get(self, url, **kwargs):
        self.asked.append(url)
        response = requests.Response()
        response.status_code = self.status
        response.url = self.final or url
        response._content = b"<html><h1>Page</h1></html>"
        return response


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/beatport.com/artist/a/1",
        "https://beatport.com.evil.example/release/a/1",
    ],
)
def test_request_html_sends_nothing_for_an_off_site_url(monkeypatch, url):
    session = _Answering()
    monkeypatch.setattr(beatport, "SESSION", session)
    assert beatport.request_html(url) is None
    assert session.asked == []


def test_the_artwork_cdn_is_still_beatport():
    url = "https://geo-media.beatport.com/image_size/500x500/a.jpg"
    assert beatport.is_beatport_url(url) is True
    assert beatport.is_beatport_artwork_url(url) is True


@pytest.mark.parametrize("status", [200, 403, 429])
def test_an_off_site_redirect_is_asked_once_and_does_not_mark_beatport_down(
    monkeypatch, status
):
    session = _Answering(status, final="https://evil.example/landing")
    monkeypatch.setattr(beatport, "SESSION", session)
    monkeypatch.setattr(beatport.time, "sleep", lambda s: None)
    with search_health.collect() as log:
        assert beatport.request_html("https://www.beatport.com/track/a/1") is None
    assert len(session.asked) == 1
    assert log.worst_kind() is None
    assert search_health.is_down(search_health.BACKEND_BEATPORT_WEB) is False


def test_a_hyphenated_language_prefix_is_still_a_track_url():
    assert beatport.is_track_url("https://www.beatport.com/pt-br/track/song/123")


def test_the_fallback_search_only_opens_beatport_pages(monkeypatch):
    class Ddgs:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def text(self, *args, **kwargs):
            return [
                {"href": "https://evil.example/beatport.com/artist/a/1"},
                {"href": "https://www.beatport.com/artist/bicep/2"},
            ]

    monkeypatch.setattr(beatport, "DDGS", Ddgs)
    monkeypatch.setitem(beatport.SETTINGS, "DDG_PREFLIGHT_ENABLED", False)
    with mock.patch.object(beatport, "request_html", return_value=None) as fetch:
        beatport.ddg_track_urls(1, "glue bicep", 10)
    opened = {call.args[0] for call in fetch.call_args_list}
    assert opened == {"https://www.beatport.com/artist/bicep/2"}
