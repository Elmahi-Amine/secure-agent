"""Client/daemon contract: the only types both sides share.

The daemon returns every command the agent ran as a `Step`, so the client can show what happened on the server.
"""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Step(BaseModel):
    """One shell command the agent ran, and its result."""

    command: str
    reason: str = ""  # why the agent ran it (empty for the fake agent)
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_s: float = Field(ge=0)
    timed_out: bool = False


class ChatRequest(BaseModel):
    """One user message, sent to the daemon."""

    session_id: NonBlank
    message: NonBlank


class ChatResponse(BaseModel):
    """The agent's answer, plus the commands it ran to get there (in order)."""

    reply: str
    steps: list[Step] = Field(default_factory=list)
