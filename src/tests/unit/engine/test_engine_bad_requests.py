"""Hostile but valid requests answer 400, not 500 (I1 deep bodies, I2 ids past SQLite, S6 digits)."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

import pytest

from cuepoint.engine.jobs import JobStore
from cuepoint.engine.server import EngineConfig, start_engine_thread
from cuepoint.services import database_service as database_service_module
from cuepoint.utils.di_container import reset_container

TOKEN = "bh-apifuzz-token"
BIG = 2**63


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from cuepoint.engine import server as server_module
    from cuepoint.services.bootstrap import bootstrap_services
    from cuepoint.services.interfaces import IMigrationRunner
    from cuepoint.utils.di_container import get_container

    db_path = tmp_path / "cuepoint.db"
    monkeypatch.setattr(
        database_service_module, "default_database_path", lambda: db_path
    )
    reset_container()
    bootstrap_services()
    get_container().resolve(IMigrationRunner).migrate()
    store = JobStore(job_repository_provider=server_module._resolve_job_repository)
    monkeypatch.setattr(server_module, "_JOB_STORE", store)
    port = _free_port()
    httpd, thread = start_engine_thread(
        EngineConfig(host="127.0.0.1", port=port, token=TOKEN)
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        thread.join(timeout=2)
        reset_container()


def request(base, path, body=None):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


DEEP = b"[" * 100_000 + b"]" * 100_000


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/tags/create",
        "/api/v1/discover/runs/start",
        "/api/v1/library/import",
        "/api/v1/clean/match",
        "/api/v1/sets/create",
    ],
)
def test_i1_deeply_nested_body_is_a_400(engine, path):
    status, payload = request(engine, path, DEEP)
    assert status == 400, payload


@pytest.mark.unit
@pytest.mark.parametrize(
    "path,body",
    [
        (f"/api/v1/library/tracks/{BIG}", None),
        (f"/api/v1/library/tracks/{BIG}/matches", None),
        (f"/api/v1/clean/attempts/{BIG}/candidates", None),
        (f"/api/v1/collections/entries?collection_id={BIG}", None),
        (f"/api/v1/clean/duplicates?offset={BIG}", None),
        ("/api/v1/collections/delete", {"id": BIG}),
        ("/api/v1/tags/delete", {"id": BIG}),
        ("/api/v1/library/revert", {"change_id": BIG}),
        ("/api/v1/waveforms/detail/request", {"track_id": BIG}),
        ("/api/v1/discover/playlist/start", {"run_id": BIG}),
    ],
)
def test_i2_int_beyond_sqlite_range_is_not_a_500(engine, path, body):
    status, payload = request(engine, path, body)
    assert status in (400, 404), payload


@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/waveforms/detail?track_id=%D9%A1",
        "/api/v1/waveforms/detail?track_id=%C2%B2",
        "/api/v1/waveforms?track_ids=%D9%A1&width=120",
        "/api/v1/waveforms?track_ids=1&width=%D9%A1%D9%A2%D9%A3",
    ],
)
def test_s6_unusual_digits_are_a_400(engine, path):
    status, payload = request(engine, path)
    assert status == 400, payload
