"""Real calls to Groq. Skipped by default; run with: uv run pytest -m live"""

import pytest

from secure_agent.daemon.llm_agent import LLMAgent, build_groq_model
from secure_agent.daemon.settings import DaemonSettings

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def agent():
    settings = DaemonSettings()  # reads secure-agent/.env
    if settings.groq_api_key is None:
        pytest.skip("GROQ_API_KEY not set")
    return LLMAgent(build_groq_model(settings))


def test_answers_from_the_snapshot(agent):
    r = agent.reply("live-1", "How full is the root disk?")
    assert "74" in r.reply and r.steps == []


def test_remembers_earlier_turns(agent):
    agent.reply("live-2", "Remember this word for me: pineapple. Just say ok.")
    r = agent.reply("live-2", "What word did I ask you to remember? One word.")
    assert "pineapple" in r.reply.lower()
