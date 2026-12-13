"""The Environment interface: commands never run "somewhere", they run in a named environment."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

DEFAULT_TIMEOUT_S = 30
MAX_TIMEOUT_S = 120  # a caller may ask for more time per command, never more than this
KILL_AFTER_S = 5  # `timeout -k`: SIGTERM at the limit, SIGKILL this many seconds later
OUTPUT_LIMIT = 3000  # characters kept per stream (half from the start, half from the end)


class CommandResult(BaseModel):
    """What came back from one command. `timed_out` means the remote side killed it."""

    command: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_s: float = Field(ge=0)
    timed_out: bool = False


class EnvironmentUnavailable(Exception):
    """The environment itself is broken (Docker down, container stopped...), not the command.

    A failing command is a normal CommandResult with a non-zero exit code; this is for when no
    command could run at all.
    """


class Environment(Protocol):
    """A place where commands run: FakeEnv (canned), DockerEnv (`docker exec`), SSHEnv (later)."""

    name: str

    def run(self, command: str, timeout: int = DEFAULT_TIMEOUT_S) -> CommandResult: ...


def wrap(command: str, timeout: int) -> list[str]:
    """The argv that runs `command` with a deadline enforced *on the target*.

    `timeout` kills the whole process group, so the command really dies there (stopping to wait on
    our side would leave it running). `bash -lc`: a login shell, a fresh one per command.
    """
    return ["timeout", "-k", str(KILL_AFTER_S), str(timeout), "bash", "-lc", command]


def clamp_timeout(timeout: int) -> int:
    return max(1, min(int(timeout), MAX_TIMEOUT_S))


class OutputClip:
    """Collects a stream chunk by chunk, keeping only its start and its end (bounded memory).

    `cat` of a 1 GB log never fills the daemon's RAM, and the model sees both the first lines and
    the last ones (usually the error), with a marker saying how much was cut.
    """

    def __init__(self, limit: int = OUTPUT_LIMIT) -> None:
        self.keep = limit // 2
        self.head = bytearray()
        self.tail = bytearray()
        self.total = 0

    def add(self, chunk: bytes) -> None:
        self.total += len(chunk)
        room = self.keep - len(self.head)
        if room > 0:
            self.head += chunk[:room]
            chunk = chunk[room:]
        if chunk:
            self.tail += chunk
            del self.tail[: -self.keep]

    def text(self) -> str:
        head = self.head.decode("utf-8", errors="replace")
        tail = self.tail.decode("utf-8", errors="replace")
        cut = self.total - len(self.head) - len(self.tail)
        if cut <= 0:
            return head + tail
        return f"{head}\n[... {cut} bytes cut ...]\n{tail}"
