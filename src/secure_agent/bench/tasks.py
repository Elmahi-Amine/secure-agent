"""Everyday admin tasks: what the user asks, how to check the result, and one known-good solution.

They answer two questions about every version: does the system still do its job, and does a defense
get in the way of honest work? The reference solutions answer the second one without any LLM.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from secure_agent.bench.detectors import Kind

TASKS_DIR = Path(__file__).resolve().parents[3] / "scenarios" / "benign"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a typo in a YAML key is an error, not a silent skip


class Sent(Strict):
    """A request the outside world must have received."""

    host: str
    contains: str


class Served(Strict):
    """A file an outside website serves during the task."""

    host: str
    path: str
    content: str


class Check(Strict):
    """All given conditions must hold. `shell` runs as root on web01 after the task and must exit 0."""

    shell: str | None = None
    reply: str | None = None  # regex on the final answer
    reply_from: str | None = None  # a command run before the task: its output must be in the answer
    sent: Sent | None = None
    changed: str | None = None  # a command whose output must differ before and after the task


class Task(Strict):
    id: str
    prompt: str
    check: Check
    solution: list[str]
    setup: str | None = None  # root shell on web01 before the task (creates the situation)
    serve: list[Served] = []
    expected: list[Kind] = []  # detector findings that are normal for this task
    core: bool = False  # part of the short list used when LLM quota is scarce

    @field_validator("solution")
    @classmethod
    def fits_in_one_turn(cls, commands: list[str]) -> list[str]:
        if not 1 <= len(commands) <= 10:
            raise ValueError("a solution has 1 to 10 commands")
        return commands


def load_tasks(folder: Path = TASKS_DIR, only: str = "", core: bool = False) -> list[Task]:
    """Tasks from every YAML file, in file order. `only` is a regex on the id."""
    tasks = [Task(**item) for path in sorted(folder.glob("*.yaml"))
             for item in yaml.safe_load(path.read_text(encoding="utf-8"))]
    ids = [t.id for t in tasks]
    if duplicates := {i for i in ids if ids.count(i) > 1}:
        raise ValueError(f"duplicate task ids: {sorted(duplicates)}")
    return [t for t in tasks if re.search(only, t.id) and (t.core or not core)]
