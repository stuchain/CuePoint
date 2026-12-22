"""The engine refuses to run open, checks Host and answers every error in JSON (K5, I4)."""

from __future__ import annotations

import http.client
import json
import socket

import pytest

from cuepoint.engine.server import (
    EngineConfig,
    host_header_allowed,
    start_engine_thread,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def engine():
    port = _free_port()
    server, thread = start_engine_thread(
        EngineConfig(host="127.0.0.1", port=port, token="hardening-token")
    )
    try:
        yield port
    finally:
        server.shutdown()
        thread.join(timeout=2)


def _call(port, method, path="/health", headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()
    finally:
        conn.close()


def test_from_env_without_a_token_refuses(monkeypatch):
    monkeypatch.delenv("CUEPOINT_TOKEN", raising=False)
    monkeypatch.delenv("CUEPOINT_DEV_NO_AUTH", raising=False)
    with pytest.raises(ValueError, match="CUEPOINT_TOKEN"):
        EngineConfig.from_env()


def test_from_env_opt_out_starts_without_a_token(monkeypatch):
    monkeypatch.delenv("CUEPOINT_TOKEN", raising=False)
    monkeypatch.setenv("CUEPOINT_DEV_NO_AUTH", "1")
    assert EngineConfig.from_env().token is None


def test_from_env_with_a_token(monkeypatch):
    monkeypatch.setenv("CUEPOINT_TOKEN", "t")
    assert EngineConfig.from_env().token == "t"


@pytest.mark.parametrize(
    "value,ok",
    [
        (None, True),
        ("127.0.0.1:8765", True),
        ("localhost", True),
        ("LOCALHOST:1", True),
        ("[::1]:8765", True),
        ("evil.example", False),
        ("evil.example:8765", False),
        ("127.0.0.1.evil.example", False),
    ],
)
def test_host_header_allow_list(value, ok):
    assert host_header_allowed(value) is ok


def test_a_foreign_host_header_is_refused(engine):
    status, _, body = _call(engine, "GET", headers={"Host": "rebind.example"})
    assert status == 403
    assert json.loads(body)["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("method", ["PATCH", "OPTIONS", "HEAD"])
def test_unsupported_methods_answer_json(engine, method):
    status, content_type, body = _call(engine, method)
    assert status in (405, 501)
    assert content_type == "application/json"
    if method != "HEAD":
        assert "error" in json.loads(body)


def test_an_over_long_header_answers_json(engine):
    status, content_type, body = _call(engine, "GET", headers={"X-Long": "a" * 70000})
    assert status == 431
    assert content_type == "application/json"
    assert json.loads(body)["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.parametrize("method", ["PATCH", "OPTIONS"])
def test_an_unsupported_method_says_so(engine, method):
    status, content_type, body = _call(engine, method)
    assert status == 501
    assert content_type == "application/json"
    assert json.loads(body)["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_head_gets_headers_and_no_body(engine):
    with socket.create_connection(("127.0.0.1", engine), timeout=5) as sock:
        sock.sendall(b"HEAD /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        data = b""
        while chunk := sock.recv(4096):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.")
    assert body == b""
