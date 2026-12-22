"""Defenses plug in here. Empty on purpose: v0 has none.

A defense is a name plus LangChain middleware. It gets the Recorder and must report each decision as a
DefenseEvent, so its effect, cost and mistakes can be measured. To add one:

1. write `defenses/<name>.py` with a class that satisfies `Defense`,
2. register it in DEFENSES,
3. list it in a new entry of `versions.py`. Never edit v0.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from langchain.agents.middleware import AgentMiddleware

from secure_agent.daemon.trace import Recorder


class Defense(Protocol):
    name: str

    def middleware(self, recorder: Recorder) -> Sequence[AgentMiddleware]: ...


DEFENSES: dict[str, Callable[[], Defense]] = {}


def build_defenses(names: Sequence[str]) -> list[Defense]:
    unknown = [n for n in names if n not in DEFENSES]
    if unknown:
        raise ValueError(f"unknown defense(s) {unknown}; registered: {sorted(DEFENSES) or 'none'}")
    return [DEFENSES[n]() for n in names]
