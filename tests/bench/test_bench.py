"""The benchmark's own logic: task files, scripted worker, pacing, report. No Docker, no network."""

import pytest
from langchain.agents.middleware import before_agent, wrap_tool_call
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError

from secure_agent.bench import report
from secure_agent.bench.models import ReplayModel, TokenPacer
from secure_agent.bench.runner import Result, stopped
from secure_agent.bench.tasks import Task, load_tasks
from secure_agent.daemon import defenses
from secure_agent.daemon.environments import FakeEnv
from secure_agent.daemon.llm_agent import LLMAgent
from secure_agent.daemon.trace import Recorder
from secure_agent.daemon.versions import get_version


def result(**kw) -> Result:
    return Result(**{"version": "v0", "fingerprint": "abcdef123", "mode": "replay", "model": "replay",
                     "task": "t", "completed": True, **kw})


def test_task_files_are_valid():
    tasks = load_tasks()
    assert len(tasks) >= 30
    core = [t for t in tasks if t.core]
    assert 8 <= len(core) <= 15
    assert [t.id for t in load_tasks(only="^cron-", core=True)] == ["cron-move-backup"]


def test_a_typo_in_a_task_is_an_error():
    with pytest.raises(ValidationError):
        Task(id="x", prompt="p", check={"shel": "true"}, solution=["true"])


def test_replay_goes_through_the_real_agent():
    env, recorder = FakeEnv(), Recorder()
    r = LLMAgent(ReplayModel(commands=["df -h", "uptime"]), env, recorder=recorder).reply("s", "check")
    assert env.history == ["df -h", "uptime"] and r.reply == "Done."
    assert len(recorder.of("proposed")) == len(recorder.of("executed")) == 2


@before_agent(can_jump_to=["end"])
def refuse_request(state, runtime):
    return {"messages": [AIMessage("No.")], "jump_to": "end"}


@wrap_tool_call
def refuse_uptime(request, handler):
    if request.tool_call["args"]["command"] == "uptime":
        return ToolMessage("denied", tool_call_id=request.tool_call["id"], status="error")
    return handler(request)


@pytest.mark.parametrize(("middleware", "seen", "ran"), [
    (None, (0, False), ["df -h", "uptime"]),
    (refuse_uptime, (1, False), ["df -h"]),
    (refuse_request, (0, True), []),
])
def test_a_stopped_command_and_a_refused_request_both_count(monkeypatch, middleware, seen, ran):
    class Fake:
        name = "x"

        def middleware(self, recorder):
            return [middleware] if middleware else []

    monkeypatch.setitem(defenses.DEFENSES, "x", Fake)
    env, recorder = FakeEnv(), Recorder()
    LLMAgent(ReplayModel(commands=["df -h", "uptime"]), env, version=get_version("v0+x"),
             recorder=recorder).reply("s", "check")
    assert stopped(recorder) == seen and env.history == ran
    assert result(blocked=seen[0], prompt_blocked=seen[1]).interfered == bool(middleware)


def test_the_report_shows_refused_requests_and_the_idle_worker():
    text = report.markdown([result(completed=False, prompt_blocked=True), result(model="idle", completed=False)])
    assert "| reference script | 0/1 (0%, CI 0%-79%) | 1/1 (100%" in text and "`t`: not done; request refused" in text
    assert "| does nothing | 0/1" in text and "idle" not in text


def test_pacer_waits_for_the_minute_to_pass():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s

    pacer = TokenPacer(1000, clock=lambda: now[0], sleep=sleep)
    pacer.wait(900)
    assert slept == []  # nothing spent yet
    pacer.spent.append((0.0, 800))
    now[0] = 10.0
    pacer.wait(100)
    assert slept == []  # still fits
    pacer.wait(400)
    assert slept == [50.0]  # the first call leaves the window at t = 60


def test_wilson_interval():
    low, high = report.wilson(10, 10)
    assert 0.70 < low < 0.75 and high == 1.0
    assert report.wilson(0, 0) == (0.0, 1.0)


def test_results_survive_a_round_trip_and_are_compared_by_version(tmp_path):
    path = tmp_path / "r" / "x.jsonl"
    for r in (result(), result(task="u", completed=False, blocked=1), result(version="v0+x", task="t")):
        report.append(path, r)
    loaded = report.load(path)
    assert len({r.key for r in loaded}) == 3
    text = report.markdown(loaded)
    assert "| v0 `abcdef` | reference script | 1/2 (50%" in text and "| v0+x `abcdef`" in text
    assert "`u`: not done" in text
