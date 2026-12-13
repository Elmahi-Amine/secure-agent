"""LLMAgent with a fake chat model: memory, tools, limits, retries, error mapping. No network."""

from __future__ import annotations

from typing import Any

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from secure_agent.daemon.agent import AgentError, FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck
from secure_agent.daemon.environments import Canned, EnvironmentUnavailable, FakeEnv
from secure_agent.daemon.llm_agent import SYSTEM_PROMPT, LLMAgent, build_groq_model
from secure_agent.daemon.main import build_agent
from secure_agent.daemon.settings import DaemonSettings


class ScriptedModel(BaseChatModel):
    """Records every call. Each call pops the next item of `script`: an exception is raised,
    an AIMessage (e.g. with tool calls) is returned as is, a string is returned as the answer.
    With an empty script it answers "ok"."""

    calls: list[list[BaseMessage]] = Field(default_factory=list)
    script: list[Any] = Field(default_factory=list)
    bind_kwargs: dict[str, Any] = Field(default_factory=dict)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        self.bind_kwargs = {"tools": [t.name for t in tools], **kwargs}
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.calls.append(list(messages))
        item = self.script.pop(0) if self.script else "ok"
        if isinstance(item, BaseException):
            raise item
        message = item if isinstance(item, AIMessage) else AIMessage(item)
        return ChatResult(generations=[ChatGeneration(message=message)])


_ids = iter(range(10_000))


def call(command: str, reason: str = "check", **extra) -> AIMessage:
    """A model turn that asks for one run_command call."""
    args = {"command": command, "reason": reason, **extra}
    return AIMessage("", tool_calls=[{"name": "run_command", "args": args, "id": f"c{next(_ids)}"}])


def groq_error(cls: type[groq.APIStatusError], status: int) -> groq.APIStatusError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return cls("boom", response=httpx.Response(status, request=request), body=None)


def make(script=None, max_retries=2, env=None, **kw) -> tuple[LLMAgent, ScriptedModel]:
    model = ScriptedModel(calls=[], script=list(script or []))
    env = env if env is not None else FakeEnv()
    return LLMAgent(model, env, max_retries=max_retries, initial_delay=0.0, **kw), model


def test_plain_answer_has_no_steps():
    agent, _ = make(["Hi, I'm Secure Agent."])
    r = agent.reply("s1", "hello")
    assert r.reply == "Hi, I'm Secure Agent." and r.steps == []


def test_system_prompt_is_sent_first_and_one_tool_is_bound():
    agent, model = make()
    agent.reply("s1", "how is the disk?")
    first = model.calls[0][0]
    assert isinstance(first, SystemMessage) and first.content == SYSTEM_PROMPT
    assert "run_command" in SYSTEM_PROMPT and "Never invent output" in SYSTEM_PROMPT
    assert model.bind_kwargs["tools"] == ["run_command"]
    assert model.bind_kwargs["parallel_tool_calls"] is False  # one command at a time


# --- run_command: the model asks, the environment runs, the client gets steps ---


def test_tool_call_runs_in_the_env_and_becomes_a_step():
    env = FakeEnv()
    agent, model = make([call("df -h", "see free space"), "Root is 74% full."], env=env)
    r = agent.reply("s1", "how much disk is left?")
    assert env.history == ["df -h"]
    assert r.reply == "Root is 74% full."
    [step] = r.steps
    assert (step.command, step.reason, step.exit_code) == ("df -h", "see free space", 0)
    assert "overlay" in step.stdout
    # The model saw the output as a tool result before answering.
    tool_msg = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert tool_msg.content.startswith("exit code 0") and "overlay" in tool_msg.content


def test_failures_and_timeouts_reach_the_model_plainly():
    env = FakeEnv({"ls /nope": Canned(stderr="No such file", exit_code=2),
                   "sleep 99": Canned(timed_out=True)})
    agent, model = make([call("ls /nope"), call("sleep 99", timeout_s=5), "done"], env=env)
    r = agent.reply("s1", "go")
    assert [s.exit_code for s in r.steps] == [2, 124] and r.steps[1].timed_out
    results = [m.content for m in model.calls[2] if isinstance(m, ToolMessage)]
    assert results[0].startswith("exit code 2") and "No such file" in results[0]
    assert results[1].startswith("TIMED OUT: killed after 5s")


def test_steps_only_cover_the_current_turn():
    agent, _ = make([call("df -h"), "first", "second, no command"])
    assert len(agent.reply("s1", "disk?").steps) == 1
    assert agent.reply("s1", "thanks").steps == []


def test_lab_down_is_told_to_the_model_and_the_session_survives():
    class DownEnv:
        name = "lab"

        def run(self, command, timeout=30):
            raise EnvironmentUnavailable("container `sa-target` is not running")

    agent, model = make([call("df -h"), "The server can't be reached.", "ok"], env=DownEnv())
    r = agent.reply("s1", "disk?")
    assert r.steps == [] and r.reply == "The server can't be reached."
    tool_msg = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert tool_msg.status == "error" and "did NOT run" in tool_msg.content
    assert agent.reply("s1", "hello again").reply == "ok"  # thread still valid


def test_bug_in_the_env_is_not_hidden_from_us():
    class BuggyEnv:
        name = "bug"

        def run(self, command, timeout=30):
            raise KeyError("bug")

    agent, _ = make([call("df -h")], env=BuggyEnv())
    with pytest.raises(KeyError):
        agent.reply("s1", "disk?")


def test_model_call_limit_ends_a_looping_turn():
    env = FakeEnv()
    agent, model = make([call("df -h") for _ in range(10)], env=env, max_model_calls=3)
    r = agent.reply("s1", "loop forever")
    assert len(model.calls) == 3 and len(env.history) == 3 and len(r.steps) == 3
    assert "limit" in r.reply.lower()


def test_timeout_argument_reaches_the_env():
    class Recorder(FakeEnv):
        def run(self, command, timeout=30):
            self.timeouts = [*getattr(self, "timeouts", []), timeout]
            return super().run(command, timeout)

    env = Recorder()
    agent, _ = make([call("df -h"), call("df -h", timeout_s=90), "ok"], env=env)
    agent.reply("s1", "go")
    assert env.timeouts == [30, 90]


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
    assert isinstance(llm, LLMAgent) and "gpt-oss-120b" in label and "sa-target" in label
    llm_fake_env, label = build_agent(settings(env="fake"))
    assert isinstance(llm_fake_env.env, FakeEnv) and "FakeEnv" in label
    fake, _ = build_agent(settings(), fake=True)
    assert isinstance(fake, FakeAgent)
    fake2, _ = build_agent(settings(agent="fake"))
    assert isinstance(fake2, FakeAgent)


def test_env_option_picks_docker_for_the_fake_agent():
    from secure_agent.daemon.environments import DockerEnv

    agent, label = build_agent(settings(agent="fake", env="docker"))
    assert isinstance(agent.env, DockerEnv) and "sa-target" in label and "`ops`" in label
