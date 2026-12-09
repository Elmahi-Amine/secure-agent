"""Reading user input.

In a real terminal: prompt_toolkit (history with the up arrow, slash-command completion, a status bar).
When input is piped or in tests: plain line reading.
Both raise KeyboardInterrupt on Ctrl+C and EOFError at end of input.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from typing import Protocol

from rich.console import Console


class LineReader(Protocol):
    def read(self) -> str: ...


class PlainReader:
    def __init__(self, console: Console) -> None:
        self.console = console

    def read(self) -> str:
        return self.console.input("> ")


class PromptReader:
    def __init__(self, commands: Iterable[str], status: Callable[[], str]) -> None:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.completion import WordCompleter
        from prompt_toolkit.history import InMemoryHistory
        from prompt_toolkit.styles import Style

        self._status = status
        self._session = PromptSession(
            history=InMemoryHistory(),
            # sentence=True: complete the whole line, so only input starting with "/" matches.
            completer=WordCompleter(list(commands), sentence=True),
            complete_while_typing=True,
            bottom_toolbar=self._toolbar,
            style=Style.from_dict({
                "prompt": "#5fafd7 bold",
                "placeholder": "#6c6c6c",
                "bottom-toolbar": "noreverse #6c6c6c",
            }),
        )

    def _toolbar(self):
        return [("class:bottom-toolbar", f"  {self._status()}")]

    def read(self) -> str:
        print()  # breathing room above the prompt
        return self._session.prompt(
            [("class:prompt", "> ")],
            placeholder=[("class:placeholder", 'Try "how much disk is left?"  ·  /help')],
        )


def make_reader(console: Console, commands: Iterable[str], status: Callable[[], str]) -> LineReader:
    if sys.stdin.isatty() and sys.stdout.isatty():
        return PromptReader(commands, status)
    return PlainReader(console)
