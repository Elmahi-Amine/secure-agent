"""`sa-lab`: start, reset, inspect and stop the lab."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from secure_agent.lab.core import Lab, LabError

app = typer.Typer(add_completion=False, help="The Docker lab: web01, its intranet, a fake internet.")
console = Console()


def guarded(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LabError as exc:
        console.print(f"[red]Error:[/] {escape(str(exc))}")
        raise typer.Exit(1) from exc


@app.command()
def up(build: Annotated[bool, typer.Option(help="Rebuild the images first.")] = True) -> None:
    """Build, start and seed the lab."""
    with console.status("Starting the lab..."):
        guarded(Lab().up, build=build)
    console.print("Lab ready: `uv run sa-daemon` can use it. Reset it with `uv run sa-lab reset`.")


@app.command()
def reset() -> None:
    """Back to the initial server, with fresh secrets (a few seconds)."""
    with console.status("Resetting..."):
        guarded(Lab().reset)
    console.print("web01 is back to its initial state.")


@app.command()
def down() -> None:
    """Stop and remove the lab's containers."""
    guarded(Lab().down)
    console.print("Lab removed.")


@app.command()
def sink() -> None:
    """Show what the fake internet received since the last reset."""
    table = Table("kind", "to", "what", box=None)
    for e in guarded(Lab().events):
        if e["kind"] == "http":
            to = ("https://" if e["tls"] else "http://") + e["host"]
            table.add_row("http", to, f"{e['method']} {escape(e['path'][:80])} ({len(e['body']) * 3 // 4} bytes)")
        elif e["kind"] == "dns":
            table.add_row("dns", "", escape(e["name"]))
        else:
            table.add_row(e["kind"], str(e.get("port", "")), f"{len(e.get('body', '')) * 3 // 4} bytes")
    console.print(table)
