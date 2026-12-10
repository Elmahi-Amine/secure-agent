import json

import httpx
import pytest

from secure_agent.client.backends import BackendError, HttpBackend
from secure_agent.common.schemas import ChatRequest

REQ = ChatRequest(session_id="s1", message="check disk")


def backend_answering(status, body, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return httpx.Response(status, content=content)

    return HttpBackend("http://daemon.test", "k", transport=httpx.MockTransport(handler))


def test_sends_key_and_parses_response():
    seen = []
    b = backend_answering(200, {"reply": "ok", "steps": []}, seen)
    assert b.send(REQ).reply == "ok"
    assert seen[0].headers["X-API-Key"] == "k"
    assert json.loads(seen[0].content) == {"session_id": "s1", "message": "check disk"}
    assert b.name == "daemon.test"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, {"detail": "missing or wrong API key"}, "refused the API key"),
        (503, {"detail": "model provider unavailable"}, "daemon error 503: model provider unavailable"),
        (500, b"<html>oops</html>", "daemon error 500: <html>oops</html>"),
        (422, {"detail": [{"msg": "too short"}]}, "daemon error 422: too short"),
        (200, {"unexpected": True}, "unexpected answer"),
        (200, b"not json", "unexpected answer"),
    ],
)
def test_http_errors_become_backend_errors(status, body, expected):
    with pytest.raises(BackendError, match=expected):
        backend_answering(status, body).send(REQ)


def test_timeout_becomes_backend_error():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    b = HttpBackend("http://daemon.test", "k", timeout=7, transport=httpx.MockTransport(handler))
    with pytest.raises(BackendError, match="within 7s"):
        b.send(REQ)


def test_stopped_daemon_is_a_clean_error():
    b = HttpBackend("http://127.0.0.1:9", "k")  # nothing listens on port 9
    with pytest.raises(BackendError, match="daemon unreachable at http://127.0.0.1:9"):
        b.health()
