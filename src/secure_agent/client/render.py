"""All terminal output of the client (Rich). Every function takes the console, so tests can capture it.

Layout, inspired by agent CLIs:

    ⏺ Bash(df -h)  0.04s
      ⎿  Filesystem      Size  Used Avail Use% Mounted on
         overlay          59G   41G   15G  74% /
         … +3 lines (/expand to show)

    ⏺ The root filesystem is 74% full...
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext

from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from secure_agent.common.schemas import ChatResponse, Step

ACCENT = "#5fafd7"
BULLET = "⏺"
ELBOW = "  ⎿  "
MAX_OUTPUT_LINES = 6
VERBS = ("Thinking", "Inspecting", "Checking", "Investigating", "Pondering", "Grepping")


def _with_gutter(gutter: Text, body: RenderableType) -> Table:
    """Two columns, so wrapped lines stay aligned under the body instead of under the gutter."""
    grid = Table.grid(padding=0)
    grid.add_column(width=gutter.cell_len, no_wrap=True)
    grid.add_column(overflow="fold")
    grid.add_row(gutter, body)
    return grid


def render_welcome(console: Console, backend_name: str, session_id: str) -> None:
    body = Group(
        Text.assemble(("✻ ", ACCENT), ("Welcome to ", ""), ("Secure Agent", "bold"), "!"),
        Text(""),
        Text("  /help for help, /exit to quit", style="dim"),
        Text(""),
        Text.assemble(("  backend: ", "dim"), backend_name),
        Text.assemble(("  session: ", "dim"), session_id[:8]),
    )
    console.print(Panel.fit(body, border_style=ACCENT, padding=(0, 2, 0, 1)))


def render_help(console: Console, commands: dict[str, str], triggers: Iterable[str] = ()) -> None:
    table = Table.grid(padding=(0, 2))
    table.add_column(style=ACCENT, no_wrap=True)
    table.add_column()
    for name, help_text in commands.items():
        table.add_row(name, help_text)
    parts: list[RenderableType] = [Text("Commands", style="bold"), table]
    triggers = list(triggers)
    if triggers:
        parts += [Text(""), Text("Mock backend: put one of these words in your message", style="bold"),
                  Text("  " + ", ".join(triggers), style="dim")]
    console.print()
    console.print(Group(*parts))


def render_step(console: Console, step: Step, max_lines: int | None = MAX_OUTPUT_LINES) -> None:
    color = "yellow" if step.timed_out else ("green" if step.exit_code == 0 else "red")
    # Command and output are plain Text: never parsed as Rich markup, so "[error]" prints as is.
    console.print(Text.assemble((f"{BULLET} ", color), ("Bash", "bold"), "(", step.command, ")",
                                (f"  {step.duration_s:.2f}s", "dim")))

    body = Text()
    if step.reason:
        body.append(step.reason + "\n", style="dim italic")
    if step.timed_out:
        body.append(f"Timed out after {step.duration_s:.0f}s\n", style="yellow")
    elif step.exit_code != 0:
        body.append(f"Exit code {step.exit_code}\n", style="red")

    lines = [(line, None) for line in step.stdout.splitlines()]
    lines += [(line, "red") for line in step.stderr.splitlines()]
    shown = lines if max_lines is None else lines[:max_lines]
    for line, style in shown:
        body.append(line + "\n", style=style)
    if hidden := len(lines) - len(shown):
        body.append(f"… +{hidden} lines (/expand to show)", style="dim")
    if not lines and not step.timed_out and step.exit_code == 0:
        body.append("(No output)", style="dim")
    body.rstrip()

    console.print(_with_gutter(Text(ELBOW, style="dim"), body))


def render_reply(console: Console, reply: str) -> None:
    console.print(_with_gutter(Text(f"{BULLET} "), Markdown(reply)))


def render_response(console: Console, response: ChatResponse,
                    max_lines: int | None = MAX_OUTPUT_LINES) -> None:
    for step in response.steps:
        console.print()
        render_step(console, step, max_lines)
    console.print()
    render_reply(console, response.reply)
    console.print()


def render_error(console: Console, message: str) -> None:
    console.print()
    console.print(Text.assemble((f"{BULLET} ", "red"), ("Error: ", "bold red"), (message, "red")))
    console.print()


def render_interrupted(console: Console) -> None:
    console.print(Text(f"{ELBOW}Interrupted", style="red"))
    console.print()


def render_info(console: Console, message: str) -> None:
    console.print(Text(f"{ELBOW}{message}", style="dim"))


class _Thinking:
    """Spinner whose text shows elapsed seconds. Live calls __rich__ on every refresh."""

    def __init__(self) -> None:
        self.start = time.monotonic()
        self.verb = random.choice(VERBS)
        self.spinner = Spinner("dots", style=ACCENT)

    def __rich__(self) -> Spinner:
        elapsed = int(time.monotonic() - self.start)
        self.spinner.update(text=Text.assemble((f"{self.verb}… ", ACCENT),
                                               (f"({elapsed}s · ctrl+c to interrupt)", "dim")))
        return self.spinner


@contextmanager
def thinking(console: Console) -> Iterator[None]:
    """Show the spinner while waiting for the backend; nothing when output isn't a terminal."""
    live = (Live(_Thinking(), console=console, transient=True, refresh_per_second=10)
            if console.is_terminal else nullcontext())
    with live:
        yield
