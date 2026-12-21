"""K1: only a link on Beatport's own host is a Beatport track, and only that is fetched."""

from __future__ import annotations

from unittest import mock

import pytest

from cuepoint.data import beatport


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
