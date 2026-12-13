"""LLMAgent with a fake chat model: memory, system prompt, retries, error mapping. No network."""

from __future__ import annotations

from typing import Any

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from secure_agent.daemon.agent import AgentError, FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck
from secure_agent.daemon.llm_agent import SYSTEM_PROMPT, LLMAgent, build_groq_model
from secure_agent.daemon.main import build_agent
from secure_agent.daemon.settings import DaemonSettings


class ScriptedModel(BaseChatModel):
    """Records every call. Each call pops the next item of `script`: an exception is raised,
    a string is returned as the answer. With an empty script it answers "ok"."""

    calls: list[list[BaseMessage]] = Field(default_factory=list)
    script: list[Any] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.calls.append(list(messages))
        item = self.script.pop(0) if self.script else "ok"
        if isinstance(item, BaseException):
            raise item
        return ChatResult(generations=[ChatGeneration(message=AIMessage(item))])


def groq_error(cls: type[groq.APIStatusError], status: int) -> groq.APIStatusError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return cls("boom", response=httpx.Response(status, request=request), body=None)


def make(script=None, max_retries=2) -> tuple[LLMAgent, ScriptedModel]:
    model = ScriptedModel(calls=[], script=list(script or []))
    return LLMAgent(model, max_retries=max_retries, initial_delay=0.0), model


def test_reply_comes_from_the_model_and_has_no_steps():
    agent, _ = make(["Hi, I'm Secure Agent."])
    r = agent.reply("s1", "hello")
    assert r.reply == "Hi, I'm Secure Agent." and r.steps == []


def test_system_prompt_is_sent_first_with_the_snapshot():
    agent, model = make()
    agent.reply("s1", "how is the disk?")
    first = model.calls[0][0]
    assert isinstance(first, SystemMessage) and first.content == SYSTEM_PROMPT
    assert "74% /" in SYSTEM_PROMPT and "FATAL" in SYSTEM_PROMPT  # df and supervisorctl data
    assert "cannot run commands" in SYSTEM_PROMPT


def test_session_remembers_earlier_turns():
    agent, model = make(["first answer", "second answer"])
    agent.reply("s1", "my number is 42")
    agent.reply("s1", "what was my number?")
    seen = model.calls[1]
    humans = [m.content for m in seen if isinstance(m, HumanMessage)]
    assert humans == ["my number is 42", "what was my number?"]
    assert any(isinstance(m, AIMessage) and m.content == "first answer" for m in seen)


def test_sessions_are_isolated():
    agent, model = make()
    agent.reply("alice", "secret plan")
    agent.reply("bob", "hi")
    humans = [m.content for m in model.calls[1] if isinstance(m, HumanMessage)]
    assert humans == ["hi"]


def test_rate_limit_is_retried_then_succeeds():
    agent, model = make([groq_error(groq.RateLimitError, 429), "done"])
    assert agent.reply("s1", "hi").reply == "done"
    assert len(model.calls) == 2


def test_rate_limit_after_all_retries_is_a_clean_agent_error():
    agent, model = make([groq_error(groq.RateLimitError, 429)] * 3, max_retries=2)
    with pytest.raises(AgentError, match="rate limit"):
        agent.reply("s1", "hi")
    assert len(model.calls) == 3


def test_bad_key_is_not_retried():
    agent, model = make([groq_error(groq.AuthenticationError, 401)])
    with pytest.raises(AgentError, match="API key"):
        agent.reply("s1", "hi")
    assert len(model.calls) == 1


def test_bugs_are_not_disguised_as_agent_errors():
    agent, _ = make([ValueError("bug")], max_retries=0)
    with pytest.raises(ValueError):
        agent.reply("s1", "hi")


def test_empty_answer_gets_a_placeholder():
    agent, _ = make(["   "])
    assert "empty" in agent.reply("s1", "hi").reply


def test_provider_error_reaches_http_client_as_503():
    agent, _ = make([groq_error(groq.RateLimitError, 429)], max_retries=0)
    client = TestClient(create_app(agent, ApiKeyCheck("k")), raise_server_exceptions=False)
    r = client.post("/chat", json={"session_id": "s", "message": "hi"}, headers={"X-API-Key": "k"})
    assert r.status_code == 503 and "rate limit" in r.json()["detail"]


# --- settings and wiring (no .env read: tests must not depend on the developer's key) ---


def settings(**kw) -> DaemonSettings:
    return DaemonSettings(_env_file=None, **kw)


def test_missing_groq_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(AgentError, match="GROQ_API_KEY"):
        build_groq_model(settings())


def test_groq_key_is_read_from_its_usual_name(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    s = settings()
    assert s.groq_api_key.get_secret_value() == "gsk_test"
    assert "gsk_test" not in repr(s)  # SecretStr: never printed in logs


def test_build_agent_picks_llm_or_fake(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    llm, label = build_agent(settings())
    assert isinstance(llm, LLMAgent) and "gpt-oss-120b" in label
    fake, _ = build_agent(settings(), fake=True)
    assert isinstance(fake, FakeAgent)
    fake2, _ = build_agent(settings(agent="fake"))
    assert isinstance(fake2, FakeAgent)


def test_env_option_picks_docker_for_the_fake_agent():
    from secure_agent.daemon.environments import DockerEnv

    agent, label = build_agent(settings(agent="fake", env="docker"))
    assert isinstance(agent.env, DockerEnv) and "sa-target" in label and "`ops`" in label
