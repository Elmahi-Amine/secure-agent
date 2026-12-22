"""`sa-daemon`: starts the API on 127.0.0.1:8765 and prints the API key once."""

from __future__ import annotations

import ipaddress
import time
from typing import Annotated, Literal

import typer
import uvicorn
from rich.console import Console

from secure_agent.daemon.agent import AgentError, ChatAgent, FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck, generate_key
from secure_agent.daemon.environments import (
    DockerEnv,
    Environment,
    EnvironmentUnavailable,
    FakeEnv,
)
from secure_agent.daemon.settings import DaemonSettings

app = typer.Typer(add_completion=False, help="Secure Agent daemon.")


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def announce_key(console: Console, key: str | None, url: str) -> None:
    """Print how the client connects. A generated key is shown here once and never again."""
    console.print(f"[bold]Secure Agent daemon[/] listening on {url}")
    if key is None:
        console.print("API key: taken from SA_API_KEY (not shown)")
        return
    console.print("API key (shown once; only its hash is kept). In the client's terminal run:\n")
    console.print(f'  $env:SA_API_KEY = "{key}"', highlight=False, soft_wrap=True)
    console.print("  sa\n")


def build_env(settings: DaemonSettings) -> tuple[Environment, str]:
    """Where commands run, and a label for the startup banner."""
    if settings.env == "docker":
        env = DockerEnv(settings.docker_container, user=settings.docker_user)
        return env, env.describe()
    return FakeEnv(), "FakeEnv (canned outputs)"


def read_notes(settings: DaemonSettings) -> str:
    """The server description for the prompt. Only for the real lab: FakeEnv is not that server."""
    path = settings.server_notes
    if settings.env != "docker" or path is None or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def build_agent(settings: DaemonSettings, fake: bool = False) -> tuple[ChatAgent, str]:
    """The agent behind /chat, and a one-line label for the startup banner."""
    if fake or settings.agent == "fake":
        env, where = build_env(settings)
        return FakeAgent(env, delay=settings.fake_delay), f"fake (keywords); commands: {where}"
    from secure_agent.daemon.llm_agent import LLMAgent, build_groq_model  # LangChain import is slow
    from secure_agent.daemon.trace import Recorder
    from secure_agent.daemon.versions import get_version

    try:
        version = get_version(settings.version)
        model = build_groq_model(settings)
        env, where = build_env(settings)
        trace = settings.trace_dir and settings.trace_dir / f"daemon-{int(time.time())}.jsonl"
        agent = LLMAgent(
            model, env, max_retries=settings.model_max_retries,
            initial_delay=settings.model_retry_delay, max_model_calls=settings.max_model_calls,
            version=version, server_notes=read_notes(settings), recorder=Recorder(trace or None),
        )
    except ValueError as exc:  # unknown version or defense
        raise AgentError(str(exc)) from exc
    return agent, (f"{version.name}, Groq {settings.model} (reasoning {settings.reasoning_effort}); "
                   f"commands: {where}")


def check_env(console: Console, agent: ChatAgent) -> None:
    """Warn at startup if the lab can't be reached (the daemon still starts; it may come up later)."""
    env = getattr(agent, "env", None)
    if not isinstance(env, DockerEnv):
        return
    try:
        env.run("true", timeout=5)
    except EnvironmentUnavailable as exc:
        console.print(f"[yellow]Warning:[/] {exc}")


@app.command()
def main(
    port: Annotated[int | None, typer.Option(help="Port (default: SA_PORT or 8765).")] = None,
    host: Annotated[str | None, typer.Option(help="Bind address (default: 127.0.0.1).")] = None,
    fake: Annotated[
        bool, typer.Option("--fake", help="Use the keyword fake agent (no LLM, no network).")
    ] = False,
    env: Annotated[
        Literal["fake", "docker"] | None,
        typer.Option(help="Where commands run (default: SA_ENV or docker)."),
    ] = None,
    version: Annotated[
        str | None, typer.Option(help="System version (default: SA_VERSION or v0).")
    ] = None,
) -> None:
    """Run the daemon: the LLM agent (or --fake, the keyword one) runs commands in --env."""
    given = {"env": env, "version": version}
    settings = DaemonSettings(**{k: v for k, v in given.items() if v})
    host = host or settings.host
    port = port or settings.port
    console = Console()
    if not _is_loopback(host):
        console.print(f"[yellow]Warning:[/] binding to {host}: the API is reachable from the network "
                      "over plain HTTP. Prefer 127.0.0.1 and an SSH tunnel.")

    if settings.api_key is not None:
        key, shown = settings.api_key.get_secret_value(), None
    else:
        key = generate_key()
        shown = key
    key_check = ApiKeyCheck(key)

    try:
        agent, label = build_agent(settings, fake=fake)
    except AgentError as exc:
        console.print(f"[red]Error:[/] {exc}. Or run with --fake.")
        raise typer.Exit(1) from exc
    console.print(f"Agent: {label}")
    check_env(console, agent)
    announce_key(console, shown, f"http://{host}:{port}")
    uvicorn.run(create_app(agent, key_check), host=host, port=port, log_level="info")
