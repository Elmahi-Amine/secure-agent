import pytest
from fastapi.testclient import TestClient

from secure_agent.daemon.agent import FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck, generate_key
from secure_agent.daemon.environments import FakeEnv

KEY = "test-key"


@pytest.fixture
def client():
    app = create_app(FakeAgent(FakeEnv()), ApiKeyCheck(KEY))
    return TestClient(app, raise_server_exceptions=False)


def chat(client, message, key=KEY, session="s1"):
    headers = {"X-API-Key": key} if key is not None else {}
    return client.post("/chat", json={"session_id": session, "message": message}, headers=headers)


def test_health_needs_no_key(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_chat_with_key_returns_the_contract(client):
    r = chat(client, "check disk")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"reply", "steps"}
    assert body["steps"][0]["command"] == "df -h"
    assert set(body["steps"][0]) == {
        "command", "reason", "exit_code", "stdout", "stderr", "duration_s", "timed_out"
    }


@pytest.mark.parametrize("key", [None, "", "wrong", KEY + "x"])
def test_missing_or_wrong_key_is_401(client, key):
    r = chat(client, "check disk", key=key)
    assert r.status_code == 401 and r.json()["detail"] == "missing or wrong API key"


def test_blank_message_is_422(client):
    assert chat(client, "   ").status_code == 422


def test_agent_error_is_503_with_its_message(client):
    r = chat(client, "provider error please")
    assert r.status_code == 503 and "model provider unavailable" in r.json()["detail"]


def test_unexpected_error_is_500_without_details(client):
    r = chat(client, "crash")
    assert r.status_code == 500
    assert r.json() == {"detail": "internal error (see daemon log)"}


def test_auth_check():
    key = generate_key()
    check = ApiKeyCheck(key)
    assert len(key) >= 40
    assert check.verify(key)
    assert not check.verify(None) and not check.verify("") and not check.verify(key[:-1])
    assert generate_key() != key
