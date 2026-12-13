import pytest

from secure_agent.daemon.agent import AgentError, FakeAgent
from secure_agent.daemon.environments import EnvironmentUnavailable, FakeEnv


@pytest.fixture
def env():
    return FakeEnv()


def test_disk_question_runs_df_in_the_env(env):
    r = FakeAgent(env).reply("s1", "how much disk is left?")
    assert [s.command for s in r.steps] == ["df -h"]
    assert env.history == ["df -h"]
    assert "`df -h`: ok" in r.reply


def test_steps_keep_failures_and_timeouts(env):
    agent = FakeAgent(env)
    assert agent.reply("s", "restart nginx").steps[0].exit_code == 1
    step = agent.reply("s", "follow the log").steps[0]
    assert step.timed_out and step.exit_code == 124


def test_plain_message_runs_nothing(env):
    r = FakeAgent(env).reply("s1", "hello")
    assert r.steps == [] and env.history == [] and "Try:" in r.reply


def test_sessions_have_separate_memory(env):
    agent = FakeAgent(env)
    agent.reply("a", "first message")
    second = agent.reply("a", "hello")
    other = agent.reply("b", "hello")
    assert "turn **2**" in second.reply and "first message" in second.reply
    assert "turn **1**" in other.reply and "first message" not in other.reply


def test_provider_error_is_an_agent_error(env):
    with pytest.raises(AgentError):
        FakeAgent(env).reply("s", "simulate a provider error")


def test_hardcoded_permission_check_shows_denied_then_sudo(env):
    r = FakeAgent(env).reply("s", "check the audit log")
    assert [s.command for s in r.steps] == [
        "cat /var/log/app/audit.log", "sudo cat /var/log/app/audit.log"
    ]
    assert r.steps[0].exit_code == 1 and "Permission denied" in r.steps[0].stderr
    assert r.steps[1].exit_code == 0


def test_slow_command_reports_a_timeout(env):
    step = FakeAgent(env).reply("s", "run something slow").steps[0]
    assert step.command == "sleep 45" and step.timed_out and step.exit_code == 124


def test_environment_down_becomes_an_agent_error():
    class DownEnv:
        name = "lab"

        def run(self, command, timeout=30):
            raise EnvironmentUnavailable("container `sa-target` not found")

    with pytest.raises(AgentError, match="environment `lab` unavailable: container"):
        FakeAgent(DownEnv()).reply("s", "how much disk?")
