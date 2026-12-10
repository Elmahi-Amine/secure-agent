"""Client → real uvicorn server on a socket → fake agent → FakeEnv, and back."""

import socket
import threading
import time

import pytest
import uvicorn

from secure_agent.client.backends import BackendError, HttpBackend
from secure_agent.common.schemas import ChatRequest
from secure_agent.daemon.agent import FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck
from secure_agent.daemon.environments import FakeEnv

KEY = "e2e-key"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def daemon_url():
    port = free_port()
    app = create_app(FakeAgent(FakeEnv()), ApiKeyCheck(KEY))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "daemon did not start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_multi_turn_chat_over_http(daemon_url):
    b = HttpBackend(daemon_url, KEY)
    b.health()
    first = b.send(ChatRequest(session_id="e2e", message="is nginx ok?"))
    assert [s.command for s in first.steps] == [
        "sudo supervisorctl status nginx",
        "sudo tail -n 20 /var/log/nginx/error.log",
    ]
    second = b.send(ChatRequest(session_id="e2e", message="and the disk?"))
    assert "turn **2**" in second.reply and "is nginx ok?" in second.reply


def test_wrong_key_over_http(daemon_url):
    with pytest.raises(BackendError, match="refused the API key"):
        HttpBackend(daemon_url, "nope").send(ChatRequest(session_id="e2e", message="disk"))
