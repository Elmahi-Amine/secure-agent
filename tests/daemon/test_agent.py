import pytest

from secure_agent.daemon.agent import AgentError, FakeAgent
from secure_agent.daemon.environments import FakeEnv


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
