import io

import pytest
from rich.console import Console
from typer.testing import CliRunner

from secure_agent.client import cli
from secure_agent.client.backends import MockBackend

runner = CliRunner()


class CountingBackend(MockBackend):
    def __init__(self):
        super().__init__()
        self.calls = []

    def send(self, request):
        self.calls.append(request)
        return super().send(request)


@pytest.fixture
def backend(monkeypatch):
    b = CountingBackend()
    monkeypatch.setattr(cli, "make_backend", lambda *a, **k: b)
    return b


def run(*lines, args=("chat",)):
    return runner.invoke(cli.app, list(args), input="".join(f"{line}\n" for line in lines))


def test_chat_runs_a_command_and_exits_cleanly(backend):
    result = run("check disk", "/exit")
    assert result.exit_code == 0, result.output
    assert "Bash(df -h)" in result.output and "Bye!" in result.output


def test_no_subcommand_starts_chat(backend):
    result = run("/exit", args=())
    assert result.exit_code == 0 and "Welcome to" in result.output


def test_backend_error_does_not_stop_the_loop(backend):
    result = run("go offline", "check disk", "/exit")
    assert "Error: daemon unreachable" in result.output
    assert "Bash(df -h)" in result.output


def test_new_session_changes_session_id(backend):
    run("hi", "/new", "hi", "/exit")
    assert len({r.session_id for r in backend.calls}) == 2


def test_blank_lines_and_slash_commands_never_reach_backend(backend):
    run("", "   ", "/help", "/expand", "/nope", "/exit")
    assert backend.calls == []


def test_end_of_input_exits_cleanly(backend):
    result = run("hi")  # no /exit: input just ends
    assert result.exit_code == 0 and "Bye!" in result.output


def test_expand_shows_full_output(backend):
    result = run("big", "/expand", "/exit")
    assert result.output.count("2026-12-09T08:") == 206  # 6 shown first, then all 200


def test_daemon_mode_without_api_key_exits_with_help(monkeypatch):
    monkeypatch.delenv("SA_API_KEY", raising=False)
    result = runner.invoke(cli.app, ["chat"])
    assert result.exit_code == 1 and "no API key" in result.output


def test_daemon_down_at_startup_exits_cleanly(monkeypatch):
    monkeypatch.setenv("SA_API_KEY", "k")
    result = runner.invoke(cli.app, ["chat", "--url", "http://127.0.0.1:9"])  # nothing listens on 9
    assert result.exit_code == 1, result.output
    assert "daemon unreachable" in result.output and "Traceback" not in result.output


def test_mock_flag_needs_no_key(monkeypatch):
    monkeypatch.delenv("SA_API_KEY", raising=False)
    result = runner.invoke(cli.app, ["chat", "--mock"], input="/exit\n")
    assert result.exit_code == 0 and "mock" in result.output


def test_ctrl_c_twice_exits():
    class Reader:
        def read(self):
            raise KeyboardInterrupt

    console = Console(file=io.StringIO(), record=True)
    cli.run_chat(console, MockBackend(), Reader(), cli.ChatState(backend_name="mock"))
    out = console.export_text()
    assert "Press Ctrl+C again" in out and "Bye!" in out
