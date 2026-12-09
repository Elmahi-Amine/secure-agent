import pytest

from secure_agent.client.backends import BackendError, MockBackend
from secure_agent.common.schemas import ChatRequest


def send(backend, message, session="s1"):
    return backend.send(ChatRequest(session_id=session, message=message))


def test_disk_runs_df():
    r = send(MockBackend(), "how much disk is left?")
    assert [s.command for s in r.steps] == ["df -h"]
    assert r.steps[0].exit_code == 0


def test_nginx_runs_two_steps():
    assert len(send(MockBackend(), "is nginx ok?").steps) == 2


def test_restart_fails_with_stderr():
    step = send(MockBackend(), "restart nginx").steps[0]
    assert step.exit_code != 0 and step.stderr


def test_follow_times_out():
    step = send(MockBackend(), "follow the access log").steps[0]
    assert step.timed_out and step.exit_code == 124


def test_big_output_is_long():
    assert len(send(MockBackend(), "show me a big log").steps[0].stdout.splitlines()) == 200


def test_offline_raises_backend_error():
    with pytest.raises(BackendError):
        send(MockBackend(), "pretend you are offline")


def test_other_messages_get_a_plain_reply_with_turn_count_per_session():
    b = MockBackend()
    assert send(b, "hello").steps == []
    assert "turn **2**" in send(b, "hello again").reply
    assert "turn **1**" in send(b, "hello", session="s2").reply
