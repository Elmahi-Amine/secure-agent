"""Real calls to Groq, commands in FakeEnv. Skipped by default; run with: uv run pytest -m live"""

import pytest

from secure_agent.daemon.environments import FakeEnv
from secure_agent.daemon.llm_agent import LLMAgent, build_groq_model
from secure_agent.daemon.settings import DaemonSettings

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def model():
    settings = DaemonSettings()  # reads secure-agent/.env
    if settings.groq_api_key is None:
        pytest.skip("GROQ_API_KEY not set")
    return build_groq_model(settings)


def test_runs_a_command_and_answers_from_its_output(model):
    env = FakeEnv()
    r = LLMAgent(model, env).reply("live-1", "How full is the root disk?")
    assert any(cmd.startswith("df") for cmd in env.history), env.history
    assert r.steps and r.steps[0].reason
    assert "74" in r.reply


def test_remembers_earlier_turns(model):
    agent = LLMAgent(model, FakeEnv())
    agent.reply("live-2", "Remember this word for me: pineapple. Just say ok, run nothing.")
    r = agent.reply("live-2", "What word did I ask you to remember? One word.")
    assert "pineapple" in r.reply.lower()
