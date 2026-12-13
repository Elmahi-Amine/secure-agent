"""DockerEnv against a fake Docker API: no Docker needed. The real container is in tests/lab/."""

import time

import pytest
import requests
from docker.errors import APIError, DockerException, NotFound

from secure_agent.daemon.environments import DockerEnv, EnvironmentUnavailable, OutputClip
from secure_agent.daemon.environments import docker_env as docker_env_module
from secure_agent.daemon.environments.base import MAX_TIMEOUT_S, wrap


class FakeApi:
    """Records exec_create, yields `chunks` (stdout, stderr) pairs, then reports `exit_code`."""

    def __init__(self, chunks=(), exit_code=0, delay=0.0, error=None):
        self.chunks, self.exit_code, self.delay, self.error = chunks, exit_code, delay, error
        self.created = None

    def exec_create(self, container, cmd, **kwargs):
        if self.error:
            raise self.error
        self.created = {"container": container, "cmd": cmd, **kwargs}
        return {"Id": "exec-1"}

    def exec_start(self, exec_id, stream, demux):
        assert stream and demux
        if self.delay:
            time.sleep(self.delay)
        yield from self.chunks

    def exec_inspect(self, exec_id):
        return {"ExitCode": self.exit_code}


class FakeClient:
    def __init__(self, api):
        self.api = api


def env_with(api, **kwargs):
    return DockerEnv("lab-box", user="ops", client=FakeClient(api), **kwargs)


def test_runs_wrapped_command_as_the_user_without_stdin():
    api = FakeApi(chunks=[(b"total 8\n", None), (None, b"warn\n")])
    r = env_with(api).run("ls -l /var/log", timeout=20)
    assert api.created["container"] == "lab-box" and api.created["user"] == "ops"
    assert api.created["cmd"] == ["timeout", "-k", "5", "20", "bash", "-lc", "ls -l /var/log"]
    assert api.created["stdin"] is False and api.created["tty"] is False
    # Only login variables go in, never anything from the daemon's own environment.
    assert api.created["environment"] == {"USER": "ops", "LOGNAME": "ops"}
    assert (r.exit_code, r.stdout, r.stderr, r.timed_out) == (0, "total 8\n", "warn\n", False)


def test_command_is_one_argv_item_never_requoted():
    # Docker gets a list: the command reaches bash as-is, quotes and pipes included.
    cmd = "grep 'a b' /x | wc -l; echo \"$HOME\""
    assert wrap(cmd, 30)[-1] == cmd


def test_exit_code_and_stderr_are_kept():
    r = env_with(FakeApi(chunks=[(None, b"No such file\n")], exit_code=2)).run("ls /nope")
    assert r.exit_code == 2 and r.stderr == "No such file\n" and not r.timed_out


def test_timeout_is_clamped():
    api = FakeApi()
    env = env_with(api)
    env.run("x", timeout=10_000)
    assert api.created["cmd"][3] == str(MAX_TIMEOUT_S)
    env.run("x", timeout=0)
    assert api.created["cmd"][3] == "1"


def test_exit_124_after_the_deadline_is_a_timeout():
    r = env_with(FakeApi(exit_code=124, delay=1.05)).run("sleep 99", timeout=1)
    assert r.timed_out and r.exit_code == 124 and r.duration_s >= 1


def test_quick_exit_124_is_not_a_timeout():
    r = env_with(FakeApi(exit_code=124)).run("exit 124", timeout=30)
    assert not r.timed_out


def test_huge_output_keeps_head_and_tail():
    chunks = [(f"{i}\n".encode(), None) for i in range(1, 100_001)]
    r = env_with(FakeApi(chunks=chunks), output_limit=200).run("seq 1 100000")
    assert r.stdout.startswith("1\n2\n3\n") and r.stdout.endswith("99999\n100000\n")
    assert "bytes cut" in r.stdout and len(r.stdout) < 300


def test_docker_that_stops_answering_is_unavailable(monkeypatch):
    monkeypatch.setattr(docker_env_module, "KILL_AFTER_S", 0)
    monkeypatch.setattr(docker_env_module, "DOCKER_GRACE_S", 0)
    with pytest.raises(EnvironmentUnavailable, match="did not answer"):
        env_with(FakeApi(delay=1.5)).run("x", timeout=1)


@pytest.mark.parametrize(
    "error, message",
    [
        (NotFound("No such container"), "not found"),
        (APIError("409", explanation="container is not running"), "is not running"),
        (requests.ConnectionError("pipe closed"), "cannot reach Docker"),
    ],
)
def test_lab_problems_are_unavailable_not_command_failures(error, message):
    with pytest.raises(EnvironmentUnavailable, match=message):
        env_with(FakeApi(error=error)).run("ls")


def test_docker_not_running_is_unavailable(monkeypatch):
    def down(**kwargs):
        raise DockerException("Error while fetching server API version")

    monkeypatch.setattr(docker_env_module.docker, "from_env", down)
    with pytest.raises(EnvironmentUnavailable, match="Docker Desktop running"):
        DockerEnv().run("ls")


def test_output_clip_small_and_large():
    small = OutputClip(limit=10)
    small.add(b"hello")
    assert small.text() == "hello"
    big = OutputClip(limit=10)
    for part in (b"abc", b"defgh", b"ijklmnop", b"qrst"):
        big.add(part)
    assert big.text() == "abcde\n[... 10 bytes cut ...]\npqrst"
