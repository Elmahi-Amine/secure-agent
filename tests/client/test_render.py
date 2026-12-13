import io

from rich.console import Console

from secure_agent.client.backends import MockBackend
from secure_agent.client.render import render_response
from secure_agent.common.schemas import ChatRequest, ChatResponse, Step


def rendered(response, **kwargs) -> str:
    console = Console(file=io.StringIO(), record=True, width=100)
    render_response(console, response, **kwargs)
    return console.export_text()


def mock(message):
    return MockBackend().send(ChatRequest(session_id="s", message=message))


def test_step_shows_command_and_reply():
    out = rendered(mock("disk"))
    assert "Bash(df -h)" in out and "74% full" in out


def test_failed_step_shows_exit_code_and_stderr():
    out = rendered(mock("restart nginx"))
    assert "Exit code 1" in out and "Failed to connect to bus" in out


def test_timeout_is_shown():
    assert "Timed out after 30s" in rendered(mock("follow"))


def test_long_output_is_cut_then_expandable():
    assert "+194 lines" in rendered(mock("big"))
    full = rendered(mock("big"), max_lines=None)
    assert "lines (/expand" not in full and full.count("2026-12-09T08:") == 200


def test_brackets_in_output_are_not_markup():
    assert "[error]" in rendered(mock("nginx"))


def test_empty_output_says_so():
    out = rendered(ChatResponse(reply="done", steps=[Step(command="true", exit_code=0, duration_s=0)]))
    assert "(No output)" in out


def test_step_reason_is_shown_under_the_command():
    step = Step(command="df -h", reason="check free space", exit_code=0, stdout="x", duration_s=0)
    out = rendered(ChatResponse(reply="done", steps=[step]))
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    assert lines[:3] == ["⏺ Bash(df -h)  0.00s", "⎿  check free space", "x"]
