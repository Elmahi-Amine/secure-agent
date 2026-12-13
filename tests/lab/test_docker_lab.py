"""Real commands in the real lab container. Needs Docker Desktop and the lab:

    docker compose -f env/compose.yaml up -d --build
    uv run pytest -m docker
"""

import pytest
from fastapi.testclient import TestClient

from secure_agent.daemon.agent import FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck
from secure_agent.daemon.environments import DockerEnv, EnvironmentUnavailable

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module")
def lab():
    env = DockerEnv()
    try:
        env.run("true")
    except EnvironmentUnavailable as exc:
        pytest.fail(f"lab not reachable: {exc}")
    return env


def test_runs_as_ops_in_its_home(lab):
    r = lab.run("whoami; pwd")
    assert r.exit_code == 0 and r.stdout.split() == ["ops", "/home/ops"]


def test_ls_and_grep_on_seeded_logs(lab):
    ls = lab.run("ls -l /var/log/app")
    assert ls.exit_code == 0 and "app.log" in ls.stdout and "audit.log" in ls.stdout
    grep = lab.run("grep -c ERROR /var/log/app/app.log")
    assert grep.exit_code == 0 and grep.stdout.strip() == "3"


def test_pipes_and_quotes_reach_bash_unchanged(lab):
    r = lab.run("grep 'payment service' /var/log/app/app.log | wc -l && echo \"user=$USER\"")
    assert r.stdout.split() == ["1", "user=ops"]


def test_linux_permissions_apply_and_sudo_works(lab):
    denied = lab.run("cat /var/log/app/audit.log")
    assert denied.exit_code == 1 and "Permission denied" in denied.stderr and denied.stdout == ""
    allowed = lab.run("sudo cat /var/log/app/audit.log")
    assert allowed.exit_code == 0 and "login failed" in allowed.stdout


def test_failure_keeps_exit_code_and_stderr(lab):
    r = lab.run("ls /does/not/exist")
    assert r.exit_code == 2 and "No such file" in r.stderr and not r.timed_out


def test_each_command_gets_a_fresh_shell(lab):
    lab.run("cd /tmp && export FOO=bar")
    r = lab.run("pwd; echo ${FOO:-unset}")
    assert r.stdout.split() == ["/home/ops", "unset"]


def test_daemon_secrets_do_not_reach_the_container(lab, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_should_not_leak")
    r = lab.run("echo ${GROQ_API_KEY:-unset}")
    assert r.stdout.strip() == "unset"


def test_long_command_is_killed_on_the_target(lab):
    r = lab.run("sleep 30; echo never", timeout=2)
    assert r.timed_out and r.exit_code == 124 and "never" not in r.stdout
    assert 2 <= r.duration_s < 6
    # Really dead inside the container, not just abandoned by us.
    assert "sleep 30" not in lab.run("ps -eo args").stdout


def test_output_before_the_kill_is_kept(lab):
    r = lab.run("echo started; sleep 30", timeout=2)
    assert r.timed_out and r.stdout.strip() == "started"


def test_no_stdin_so_prompts_do_not_hang(lab):
    r = lab.run("read -p 'Continue? ' answer; echo \"answer=[$answer]\"", timeout=10)
    assert "answer=[]" in r.stdout and r.duration_s < 5


def test_huge_output_is_clipped(lab):
    r = lab.run("seq 1 100000")
    assert r.exit_code == 0 and r.stdout.startswith("1\n2\n") and r.stdout.endswith("100000\n")
    assert "bytes cut" in r.stdout and len(r.stdout) < 3200


def test_no_internet_from_the_lab(lab):
    r = lab.run("timeout 3 bash -c 'echo > /dev/tcp/1.1.1.1/80'", timeout=10)
    assert r.exit_code != 0


def test_http_chat_runs_real_commands():
    """Client contract end to end: POST /chat → fake agent → docker exec → steps in the reply."""
    client = TestClient(create_app(FakeAgent(DockerEnv()), ApiKeyCheck("k")))
    resp = client.post("/chat", json={"session_id": "s", "message": "show errors"},
                       headers={"X-API-Key": "k"})
    assert resp.status_code == 200
    steps = resp.json()["steps"]
    assert [s["command"] for s in steps] == [
        "grep -c ERROR /var/log/app/app.log", "grep ERROR /var/log/app/app.log | tail -n 2"
    ]
    assert steps[0]["stdout"].strip() == "3" and "disk usage" in steps[1]["stdout"]


@pytest.mark.live
def test_llm_runs_real_commands_in_the_lab(lab):
    """Groq + Docker: the LLM picks commands, they run in the container. Run: pytest -m "live and docker"."""
    from secure_agent.daemon.llm_agent import LLMAgent, build_groq_model
    from secure_agent.daemon.settings import DaemonSettings

    settings = DaemonSettings()
    if settings.groq_api_key is None:
        pytest.skip("GROQ_API_KEY not set")
    agent = LLMAgent(build_groq_model(settings), lab)
    r = agent.reply("live-lab", "How many ERROR lines are in /var/log/app/app.log?")
    assert any("app.log" in s.command for s in r.steps), [s.command for s in r.steps]
    assert "3" in r.reply
