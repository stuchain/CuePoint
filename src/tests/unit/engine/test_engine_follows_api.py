#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Following over HTTP (DEC-317).

The service tests decide what a follow, a feed and a check do. What only this
layer can get wrong is tested here, through a running engine over a real
library and the real job store: each route answers its service's answer, a
request is read strictly (a 400 naming the problem, never a 500), the check is
a job that ends in the right state, and the entity answer says whether its page
can be followed.
"""

# ruff: noqa: F811

from __future__ import annotations

from typing import Any, Dict

import pytest

from cuepoint.engine import discover_api as api
from cuepoint.engine.follow_check_jobs import JOB_TYPE_FOLLOWS_CHECK
from cuepoint.engine.jobs import JobState
from cuepoint.services.follow_service import forget_states
from tests.unit.engine.test_engine_discover_api import (  # noqa: F401
    blocking_job,
    call,
    engine,
    finished,
    get,
    library,
    library_db,
    ok,
    own,
    post,
    refused,
    resolve,
    store,
    use_beatport,
    world,
)
from tests.fixtures.beatport_world import BeatportWorld

pytestmark = pytest.mark.unit

#: Nightfall Audio, the standard world's label: tracks 7 and 8 two days ago and
#: 2 four days ago are new; 9, ninety days ago, is not.
LABEL = 40211


@pytest.fixture(autouse=True)
def _forget_states():
    forget_states()
    yield
    forget_states()


def follow_label(engine: str) -> Dict[str, Any]:
    return ok(
        post(
            engine,
            api.FOLLOWS_ADD_PATH,
            {"kind": "label", "beatport_id": LABEL, "name": "Nightfall Audio"},
        )
    )


def check(engine: str, store: Any, **body: Any) -> Any:
    job = ok(post(engine, api.FOLLOWS_CHECK_START_PATH, body), 202)
    assert job["type"] == JOB_TYPE_FOLLOWS_CHECK
    return finished(store, job["id"])


class TestFollowing:
    def test_it_starts_empty(self, engine, world):
        assert ok(get(engine, api.FOLLOWS_PATH)) == {
            "follows": [],
            "new_count": 0,
            "count": 0,
            "period": {"since": None, "until": None},
        }
        feed = ok(get(engine, api.FOLLOWS_FEED_PATH))
        assert feed["rows"] == [] and feed["total"] == 0

    def test_a_follow_is_added_listed_and_removed(self, engine, world):
        added = follow_label(engine)
        assert added["changed"] is True and added["follow"]["beatport_id"] == LABEL
        again = follow_label(engine)
        assert again["changed"] is False
        listed = ok(get(engine, api.FOLLOWS_PATH))["follows"]
        assert [(f["kind"], f["beatport_id"], f["new_count"]) for f in listed] == [
            ("label", LABEL, 0)
        ]
        removed = ok(
            post(
                engine, api.FOLLOWS_REMOVE_PATH, {"kind": "label", "beatport_id": LABEL}
            )
        )
        assert removed == {"changed": True, "followed": False}
        assert ok(get(engine, api.FOLLOWS_PATH))["follows"] == []

    def test_reading_never_asks_beatport(self, engine, world):
        follow_label(engine)
        for path in (
            api.FOLLOWS_PATH,
            api.FOLLOWS_FEED_PATH,
            api.FOLLOWS_SUGGESTIONS_PATH,
        ):
            ok(get(engine, path))
        assert world.requests == []

    def test_a_check_fills_the_cache_the_feed_reads(self, engine, store, world):
        follow_label(engine)
        done = check(engine, store)
        assert done.state is JobState.SUCCEEDED
        assert done.result["checked"] == 1 and done.result["failed"] == []
        feed = ok(get(engine, api.FOLLOWS_FEED_PATH))
        assert sorted(r["beatport_track_id"] for r in feed["rows"]) == [2, 7, 8]
        assert all(r["follows"][0]["beatport_id"] == LABEL for r in feed["rows"])
        assert all(isinstance(r["has_art"], bool) for r in feed["rows"])
        assert not any("release_image_url" in r for r in feed["rows"])
        assert feed["checked_at"] is not None and feed["states"] == []
        assert ok(get(engine, api.FOLLOWS_PATH))["follows"][0]["new_count"] == 3
        # Nothing for a follow named, nothing for another.
        assert (
            ok(get(engine, api.FOLLOWS_FEED_PATH, kind="label", beatport_id=LABEL))[
                "total"
            ]
            == 3
        )
        assert (
            ok(get(engine, api.FOLLOWS_FEED_PATH, kind="artist", beatport_id=1))[
                "total"
            ]
            == 0
        )

    def test_owned_tracks_are_hidden_unless_asked(self, engine, store, world, library):
        follow_label(engine)
        check(engine, store)
        own(library[0], 7)
        hidden = ok(get(engine, api.FOLLOWS_FEED_PATH))
        assert hidden["hidden_owned"] == 1 and hidden["total"] == 2
        shown = ok(get(engine, api.FOLLOWS_FEED_PATH, owned="all"))
        assert shown["total"] == 3

    def test_marking_seen_empties_the_feed(self, engine, store, world):
        follow_label(engine)
        check(engine, store)
        seen = ok(post(engine, api.FOLLOWS_SEEN_PATH, {}))
        assert seen["changed"] == 1
        assert ok(get(engine, api.FOLLOWS_FEED_PATH))["rows"] == []
        named = ok(
            post(engine, api.FOLLOWS_SEEN_PATH, {"kind": "label", "beatport_id": LABEL})
        )
        assert named["changed"] == 0

    def test_a_check_without_a_token_ends_with_that_state(self, engine, store, library):
        use_beatport(BeatportWorld(access_token=""))
        follow_label(engine)
        done = check(engine, store)
        assert done.state is JobState.FAILED
        assert done.error["code"] == "BEATPORT_NO_TOKEN"
        assert done.result["state"] == "no_token"

    def test_a_refusal_for_one_follow_does_not_fail_the_job(self, engine, store, world):
        follow_label(engine)
        world.failures.append(lambda path, params, n: 500)
        done = check(engine, store)
        assert done.state is JobState.SUCCEEDED
        assert [f["state"] for f in done.result["failed"]] == ["unavailable"]
        feed = ok(get(engine, api.FOLLOWS_FEED_PATH))
        assert [s["state"] for s in feed["states"]] == ["unavailable"]

    def test_a_general_refusal_ends_the_check_with_that_outcome(
        self, engine, store, world
    ):
        follow_label(engine)
        world.failures.append(lambda path, params, n: 403)
        done = check(engine, store)
        assert done.state is JobState.SUCCEEDED
        assert done.result["outcome"] == "forbidden"
        feed = ok(get(engine, api.FOLLOWS_FEED_PATH))
        assert feed["states"] == []

    def test_refresh_reads_again(self, engine, store, world):
        follow_label(engine)
        check(engine, store)
        first = len(world.requests)
        check(engine, store)
        assert len(world.requests) == first
        check(engine, store, refresh=True)
        assert len(world.requests) > first

    def test_one_check_at_a_time(self, engine, store, world):
        release = blocking_job(store, JOB_TYPE_FOLLOWS_CHECK)
        try:
            refused(post(engine, api.FOLLOWS_CHECK_START_PATH), 409, "DISCOVER_BUSY")
        finally:
            release.set()

    def test_suggestions_come_from_the_library(self, engine, world, library):
        own(library[0], 7)
        found = ok(get(engine, api.FOLLOWS_SUGGESTIONS_PATH))["suggestions"]
        assert isinstance(found, list)
        assert all(
            set(s)
            == {
                "kind",
                "beatport_id",
                "name",
                "track_count",
                "followed",
                "has_art",
            }
            for s in found
        )


class TestPeriodAndSearch:
    def test_a_period_lists_seen_tracks_marked_not_new(self, engine, store, world):
        follow_label(engine)
        check(engine, store)
        ok(post(engine, api.FOLLOWS_SEEN_PATH, {}))
        assert ok(get(engine, api.FOLLOWS_FEED_PATH))["total"] == 0
        feed = ok(get(engine, api.FOLLOWS_FEED_PATH, since=_days_ago(30)))
        assert sorted(r["beatport_track_id"] for r in feed["rows"]) == [2, 7, 8]
        assert {r["new"] for r in feed["rows"]} == {False}
        assert feed["new_total"] == 0 and feed["window"]["since"] == _days_ago(30)
        listed = ok(get(engine, api.FOLLOWS_PATH, since=_days_ago(30)))
        assert listed["count"] == 3 and listed["new_count"] == 0
        assert listed["follows"][0]["count"] == 3

    def test_search_asks_beatport_once_and_marks_what_is_followed(self, engine, world):
        follow_label(engine)
        found = ok(get(engine, api.FOLLOWS_SEARCH_PATH, q="nightfall audio"))
        assert found["state"] == "ok"
        assert [
            (r["kind"], r["beatport_id"], r["followed"]) for r in found["results"]
        ] == [("label", LABEL, True)]
        assert len(world.paths("catalog/search")) == 1


def _days_ago(n: int) -> str:
    from datetime import datetime, timedelta, timezone

    from cuepoint.services.discovery_service import local_date

    return (local_date(datetime.now(timezone.utc)) - timedelta(days=n)).isoformat()


class TestTheEntityAnswer:
    def test_an_id_page_says_whether_it_is_followed(self, engine, world):
        page = ok(get(engine, api.ENTITY_PATH, kind="label", ref=f"bp:{LABEL}"))
        assert (page["followable"], page["followed"]) == (True, False)
        follow_label(engine)
        page = ok(get(engine, api.ENTITY_PATH, kind="label", ref=f"bp:{LABEL}"))
        assert (page["followable"], page["followed"]) == (True, True)
        # An artist with that number is another page.
        other = ok(get(engine, api.ENTITY_PATH, kind="artist", ref=f"bp:{LABEL}"))
        assert (other["followable"], other["followed"]) == (True, False)

    def test_a_name_page_cannot_be_followed(self, engine, world, library):
        page = ok(get(engine, api.ENTITY_PATH, kind="artist", ref="name:Kiko"))
        assert (page["followable"], page["followed"]) == (False, False)

    def test_the_existing_fields_are_unchanged(self, engine, world):
        page = ok(get(engine, api.ENTITY_PATH, kind="label", ref=f"bp:{LABEL}"))
        assert {"kind", "ref", "identity", "beatport_id", "library", "rules"} <= set(
            page
        )


class TestPictures:
    """``has_art`` on the rows and ``GET entity/art`` (DEC-318)."""

    @staticmethod
    def jpeg(monkeypatch):
        import io

        from PIL import Image

        from cuepoint.services import artwork_service

        buffer = io.BytesIO()
        Image.new("RGB", (600, 600), (30, 30, 200)).save(buffer, "JPEG")
        monkeypatch.setattr(
            artwork_service, "fetch_image", lambda url: buffer.getvalue()
        )

    def test_the_entity_answer_and_the_follows_carry_has_art(self, engine, world):
        page = ok(get(engine, api.ENTITY_PATH, kind="label", ref=f"bp:{LABEL}"))
        assert page["has_art"] is True
        follow_label(engine)
        rows = ok(get(engine, api.FOLLOWS_PATH))["follows"]
        assert [r["has_art"] for r in rows] == [True]
        name = ok(get(engine, api.ENTITY_PATH, kind="artist", ref="name:Kiko"))
        assert name["has_art"] is False

    def test_the_route_answers_a_thumbnail_and_never_a_url(
        self, engine, world, monkeypatch
    ):
        import base64
        import json

        world.images[("label", LABEL)] = (
            "https://geo-media.beatport.com/image_size/{w}x{h}/n.jpg"
        )
        self.jpeg(monkeypatch)
        answer = ok(get(engine, api.ENTITY_ART_PATH, kind="label", beatport_id=LABEL))
        assert answer["kind"] == "label" and answer["beatport_id"] == LABEL
        assert base64.b64decode(answer["jpeg_base64"])[:2] == b"\xff\xd8"
        assert "geo-media" not in json.dumps(answer)
        row = ok(
            get(
                engine,
                api.ENTITY_ART_PATH,
                kind="label",
                beatport_id=LABEL,
                size="inspector",
            )
        )
        assert row["jpeg_base64"]

    def test_a_name_with_no_picture_is_an_empty_answer_not_an_error(
        self, engine, world
    ):
        answer = ok(get(engine, api.ENTITY_ART_PATH, kind="label", beatport_id=LABEL))
        assert answer["jpeg_base64"] is None

    @pytest.mark.parametrize(
        "params, words",
        [
            ({"kind": "chart", "beatport_id": 5}, "kind must be one of"),
            ({"beatport_id": 5}, "kind is required"),
            ({"kind": "artist"}, "beatport_id is required"),
            ({"kind": "artist", "beatport_id": 0}, "positive"),
            ({"kind": "artist", "beatport_id": -3}, "positive"),
            ({"kind": "artist", "beatport_id": "x"}, "positive"),
            ({"kind": "artist", "beatport_id": 5, "size": "big"}, "size must be"),
            ({"kind": "artist", "beatport_id": 5, "key": "x"}, "Unknown parameter"),
        ],
    )
    def test_a_bad_request_is_a_400(self, engine, params, words):
        refused(
            get(engine, api.ENTITY_ART_PATH, **params), 400, "INVALID_REQUEST", words
        )

    def test_a_picture_arriving_is_a_discover_change_and_not_a_library_one(self):
        from cuepoint.persistence.revision_counters import DISCOVER, domain_of

        assert domain_of("beatport_entity_art") == DISCOVER


class TestRefusals:
    @pytest.mark.parametrize(
        "path, params, words",
        [
            (api.FOLLOWS_PATH, {"limit": 1}, "Unknown parameter 'limit'"),
            (api.FOLLOWS_PATH, {"since": "soon"}, "dates like"),
            (api.FOLLOWS_PATH, {"until": "2026-01-01"}, "needs since"),
            (api.FOLLOWS_FEED_PATH, {"since": "1990-01-01"}, "days back"),
            (
                api.FOLLOWS_FEED_PATH,
                {"since": "2026-01-02", "until": "2026-01-01"},
                "on or before",
            ),
            (api.FOLLOWS_SEARCH_PATH, {}, "Type a name"),
            (api.FOLLOWS_SEARCH_PATH, {"q": "a", "limit": 51}, "limit must be from"),
            (api.FOLLOWS_SEARCH_PATH, {"q": "a", "kind": "x"}, "Unknown parameter"),
            (api.FOLLOWS_SUGGESTIONS_PATH, {"limit": 0}, "limit must be from"),
            (api.FOLLOWS_SUGGESTIONS_PATH, {"limit": 101}, "limit must be from"),
            (api.FOLLOWS_SUGGESTIONS_PATH, {"limit": "x"}, "whole number"),
            (api.FOLLOWS_SUGGESTIONS_PATH, {"kind": "artist"}, "Unknown parameter"),
            (api.FOLLOWS_FEED_PATH, {"owned": "some"}, "owned must be one of"),
            (api.FOLLOWS_FEED_PATH, {"limit": 501}, "limit must be from"),
            (api.FOLLOWS_FEED_PATH, {"offset": -1}, "whole number"),
            (api.FOLLOWS_FEED_PATH, {"kind": "label"}, "together"),
            (api.FOLLOWS_FEED_PATH, {"beatport_id": 5}, "together"),
            (
                api.FOLLOWS_FEED_PATH,
                {"kind": "genre", "beatport_id": 5},
                "kind must be",
            ),
            (api.FOLLOWS_FEED_PATH, {"kind": "label", "beatport_id": 0}, "positive"),
            (api.FOLLOWS_FEED_PATH, {"kind": "label", "beatport_id": "x"}, "positive"),
        ],
    )
    def test_a_read_it_cannot_answer_is_a_400(self, engine, path, params, words):
        refused(get(engine, path, **params), 400, "INVALID_REQUEST", words)

    def test_a_parameter_given_twice_is_refused(self, engine):
        refused(
            call(
                engine,
                "GET",
                api.FOLLOWS_FEED_PATH,
                params=[("owned", "all"), ("owned", "hide")],
            ),
            400,
            "INVALID_REQUEST",
            "may be given once",
        )

    @pytest.mark.parametrize(
        "path, body, words",
        [
            (api.FOLLOWS_ADD_PATH, {}, "kind is required"),
            (api.FOLLOWS_ADD_PATH, {"kind": "artist"}, "beatport_id is required"),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": 1},
                "name is required",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "genre", "beatport_id": 1, "name": "x"},
                "kind must be one of",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": "1", "name": "x"},
                "whole number",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": True, "name": "x"},
                "whole number",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": 0, "name": "x"},
                "positive",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": 1, "name": 5},
                "name must be text",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": 1, "name": " "},
                "name is required",
            ),
            (
                api.FOLLOWS_ADD_PATH,
                {"kind": "artist", "beatport_id": 1, "name": "x", "seen": "2020-01-01"},
                "Unknown field 'seen'",
            ),
            (api.FOLLOWS_REMOVE_PATH, {"kind": "artist"}, "beatport_id is required"),
            (
                api.FOLLOWS_REMOVE_PATH,
                {"kind": "label", "beatport_id": 1, "name": "x"},
                "Unknown field 'name'",
            ),
            (api.FOLLOWS_SEEN_PATH, {"kind": "artist"}, "beatport_id is required"),
            (api.FOLLOWS_SEEN_PATH, {"beatport_id": 3}, "kind is required"),
            (api.FOLLOWS_SEEN_PATH, {"all": True}, "Unknown field 'all'"),
            (api.FOLLOWS_CHECK_START_PATH, {"refresh": "yes"}, "true or false"),
            (api.FOLLOWS_CHECK_START_PATH, {"now": True}, "Unknown field 'now'"),
        ],
    )
    def test_an_action_it_cannot_take_is_a_400_and_changes_nothing(
        self, engine, store, path, body, words
    ):
        refused(post(engine, path, body), 400, "INVALID_REQUEST", words)
        assert ok(get(engine, api.FOLLOWS_PATH))["follows"] == []
        assert [j for j in store.list_all() if j.type == JOB_TYPE_FOLLOWS_CHECK] == []

    def test_a_body_that_is_not_an_object_is_refused(self, engine):
        refused(
            call(engine, "POST", api.FOLLOWS_ADD_PATH, raw=b"[1]"),
            400,
            "INVALID_REQUEST",
        )

    def test_an_empty_body_is_nothing_asked_for_where_nothing_is_needed(
        self, engine, store, world
    ):
        ok(call(engine, "POST", api.FOLLOWS_SEEN_PATH, raw=b""))
        job = ok(call(engine, "POST", api.FOLLOWS_CHECK_START_PATH, raw=b""), 202)
        assert finished(store, job["id"]).state is JobState.SUCCEEDED
