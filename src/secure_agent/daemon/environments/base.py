"""The Environment interface: commands never run "somewhere", they run in a named environment."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

DEFAULT_TIMEOUT_S = 30


class CommandResult(BaseModel):
    """What came back from one command. `timed_out` means the remote side killed it."""

    command: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_s: float = Field(ge=0)
    timed_out: bool = False


class Environment(Protocol):
    """A place where commands run: FakeEnv now, DockerEnv and SSHEnv in stage 4."""

    name: str

    def run(self, command: str, timeout: int = DEFAULT_TIMEOUT_S) -> CommandResult: ...
