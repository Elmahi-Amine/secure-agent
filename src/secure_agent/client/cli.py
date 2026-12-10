"""Console client: `sa` (or `sa chat`) starts an interactive session with the agent."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Annotated

import typer
from rich.console import Console

from secure_agent.client import render
from secure_agent.client.backends import (
    DEFAULT_URL,
    Backend,
    BackendError,
    HttpBackend,
    MockBackend,
)
from secure_agent.client.reader import LineReader, make_reader
from secure_agent.common.schemas import ChatRequest, ChatResponse

COMMANDS = {
    "/help": "Show this help",
    "/new": "Start a new session (the agent forgets the conversation)",
    "/clear": "Clear the screen and start a new session",
    "/expand": "Show the full output of the last answer's commands",
    "/exit": "Quit (also /quit, Ctrl+C twice, or Ctrl+D)",
}
QUIT = {"/exit", "/quit"}

app = typer.Typer(add_completion=False, help="Secure Agent console client.")


def new_session_id() -> str:
    return uuid.uuid4().hex


@dataclass
class ChatState:
    backend_name: str
    session_id: str = field(default_factory=new_session_id)
    last_response: ChatResponse | None = None

    def status(self) -> str:
        return f"{self.backend_name} · session {self.session_id[:8]} · / for commands"


class SetupError(Exception):
    """The client can't start (no API key, daemon down). Shown, then exit code 1."""


def make_backend(mock: bool, url: str | None = None, api_key: str | None = None) -> Backend:
    """One place to build the backend, so tests can swap it.

    The daemon backend is checked with GET /health first, so a stopped daemon is reported right away.
    """
    if mock:
        return MockBackend(delay=0.8)
    url = url or os.environ.get("SA_URL") or DEFAULT_URL
    api_key = api_key or os.environ.get("SA_API_KEY")
    if not api_key:
        raise SetupError(
            "no API key. `sa-daemon` prints one at startup: set it with "
            '$env:SA_API_KEY = "<key>" (or pass --api-key). Use --mock to try the client without a daemon.'
        )
    backend = HttpBackend(url, api_key)
    try:
        backend.health()
    except BackendError as e:
        raise SetupError(str(e)) from e
    return backend


def ask(console: Console, backend: Backend, state: ChatState, message: str) -> None:
    request = ChatRequest(session_id=state.session_id, message=message)
    try:
        with render.thinking(console):
            response = backend.send(request)
    except BackendError as e:
        render.render_error(console, str(e))
        return
    except KeyboardInterrupt:
        render.render_interrupted(console)
        return
    state.last_response = response
    render.render_response(console, response)


def handle_command(console: Console, backend: Backend, state: ChatState, command: str) -> bool:
    """Run a slash command. Returns False when the client should quit."""
    name = command.split()[0].lower()
    if name in QUIT:
        return False
    if name == "/help":
        render.render_help(console, COMMANDS, getattr(backend, "triggers", ()))
    elif name in ("/new", "/clear"):
        state.session_id = new_session_id()
        state.last_response = None
        if name == "/clear":
            console.clear()
            render.render_welcome(console, state.backend_name, state.session_id)
        else:
            render.render_info(console, f"New session {state.session_id[:8]}")
    elif name == "/expand":
        if state.last_response and state.last_response.steps:
            render.render_response(console, state.last_response, max_lines=None)
        else:
            render.render_info(console, "Nothing to expand yet")
    else:
        render.render_info(console, f"Unknown command {name}. Type /help")
    return True


def run_chat(console: Console, backend: Backend, reader: LineReader, state: ChatState) -> None:
    render.render_welcome(console, state.backend_name, state.session_id)
    ctrl_c_once = False
    while True:
        try:
            line = reader.read()
        except KeyboardInterrupt:
            if ctrl_c_once:
                break
            ctrl_c_once = True
            render.render_info(console, "Press Ctrl+C again to exit")
            continue
        except EOFError:
            break
        ctrl_c_once = False

        text = line.strip()
        if not text:
            continue
        if text.startswith("/"):
            if not handle_command(console, backend, state, text):
                break
            continue
        ask(console, backend, state, text)
    console.print("Bye!", style="dim")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Secure Agent console client. With no command, starts a chat with the daemon."""
    if ctx.invoked_subcommand is None:
        chat()


@app.command()
def chat(
    mock: Annotated[bool, typer.Option("--mock/--no-mock", help="Use canned answers, no daemon.")] = False,
    url: Annotated[
        str | None, typer.Option(help=f"Daemon URL (default: SA_URL or {DEFAULT_URL}).")
    ] = None,
    api_key: Annotated[
        str | None, typer.Option(help="API key printed by sa-daemon (default: SA_API_KEY).")
    ] = None,
) -> None:
    """Chat with the server agent."""
    console = Console()
    try:
        backend = make_backend(mock, url, api_key)
    except SetupError as e:
        render.render_error(console, str(e))
        raise typer.Exit(code=1) from e
    state = ChatState(backend_name=backend.name)
    reader = make_reader(console, [*COMMANDS, "/quit"], state.status)
    run_chat(console, backend, reader, state)
