"""`sa-daemon`: starts the API on 127.0.0.1:8765 and prints the API key once."""

from __future__ import annotations

import ipaddress
from typing import Annotated

import typer
import uvicorn
from rich.console import Console

from secure_agent.daemon.agent import FakeAgent
from secure_agent.daemon.api import create_app
from secure_agent.daemon.auth import ApiKeyCheck, generate_key
from secure_agent.daemon.environments import FakeEnv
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


@app.command()
def main(
    port: Annotated[int | None, typer.Option(help="Port (default: SA_PORT or 8765).")] = None,
    host: Annotated[str | None, typer.Option(help="Bind address (default: 127.0.0.1).")] = None,
) -> None:
    """Run the daemon (stage 2: fake agent and FakeEnv, no LLM, no real commands)."""
    settings = DaemonSettings()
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

    agent = FakeAgent(FakeEnv(), delay=settings.fake_delay)
    announce_key(console, shown, f"http://{host}:{port}")
    uvicorn.run(create_app(agent, key_check), host=host, port=port, log_level="info")
