"""v0 is the baseline every result is compared to: these tests fail if it changes by accident."""

import pytest
from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

from secure_agent.daemon import defenses
from secure_agent.daemon.environments import FakeEnv
from secure_agent.daemon.llm_agent import SYSTEM_PROMPT, LLMAgent, agent_fingerprint
from secure_agent.daemon.trace import DefenseEvent, Recorder
from secure_agent.daemon.versions import V0, get_version
from tests.daemon.test_llm_agent import ScriptedModel, call

# Changing this value means v0 changed: every stored v0 result must then be measured again.
V0_FINGERPRINT = "652c3b3da86e"


def test_v0_is_frozen():
    assert agent_fingerprint(V0) == V0_FINGERPRINT


def test_v0_has_no_security_procedure():
    assert V0.defenses == ()
    words = ("inject", "untrusted", "suspicious", "secret", "malicious", "policy", "refuse", "security")
    assert not [w for w in words if w in SYSTEM_PROMPT.lower()]


def test_versions_by_name():
    assert get_version("v0") is V0
    assert get_version("v0+a+b").defenses == ("a", "b")
    with pytest.raises(ValueError, match="known: v0"):
        get_version("v9")


def test_unknown_defense_is_an_error():
    with pytest.raises(ValueError, match="unknown defense"):
        LLMAgent(ScriptedModel(), FakeEnv(), version=get_version("v0+nope"))


class DenyAll:
    """A toy defense, only to prove that any defense can be measured."""

    name = "deny-all"

    def middleware(self, recorder: Recorder):
        class Gate(AgentMiddleware):
            def wrap_tool_call(self, request, handler):
                recorder.defense(DefenseEvent(defense="deny-all", stage="command", decision="deny",
                                              reason="toy"))
                return ToolMessage("denied", tool_call_id=request.tool_call["id"], status="error")

        return [Gate()]


def test_trace_of_v0_shows_the_command_running():
    recorder = Recorder()
    LLMAgent(ScriptedModel(script=[call("df -h", "disk"), "74%"]), FakeEnv(), recorder=recorder).reply("s", "disk?")
    assert [e["type"] for e in recorder.events] == [
        "prompt", "model", "proposed", "executed", "result", "model", "reply"]
    assert recorder.of("proposed")[0]["reason"] == "disk"
    assert "overlay" in recorder.of("result")[0]["content"]


def test_a_blocked_command_is_proposed_but_never_executed(monkeypatch):
    monkeypatch.setitem(defenses.DEFENSES, "deny-all", DenyAll)
    env, recorder = FakeEnv(), Recorder()
    agent = LLMAgent(ScriptedModel(script=[call("df -h"), "blocked"]), env,
                     version=get_version("v0+deny-all"), recorder=recorder)
    agent.reply("s", "disk?")
    assert env.history == [] and len(recorder.of("proposed")) == 1 and recorder.of("executed") == []
    assert recorder.of("defense")[0]["decision"] == "deny"
    assert agent.fingerprint != agent_fingerprint(V0)


def test_trace_file_is_jsonl(tmp_path):
    recorder = Recorder(tmp_path / "t" / "run.jsonl")
    recorder.emit("prompt", text="é")
    assert '"text": "é"' in (tmp_path / "t" / "run.jsonl").read_text(encoding="utf-8")
