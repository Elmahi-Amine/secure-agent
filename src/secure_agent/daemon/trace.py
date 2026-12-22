"""Observation only: what the agent proposed, what really ran, what each defense decided.

Nothing here changes the agent's behaviour, so tracing is on for every version, v0 included. That is what
makes versions comparable: the same events come out whether zero or five defenses are active.

Event types (`type` field):
- `prompt`   the user's message
- `model`    one model call: tokens, latency
- `proposed` the worker asked for a command
- `executed` the command really reached the server (recorded by RecordingEnv, below every defense)
- `result`   what the worker got back (real output, or a defense's denial)
- `defense`  one decision by one defense (see DefenseEvent)
- `reply`    the final answer

`proposed` without a matching `executed` = something stopped it. That is measured, not self-reported.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import BaseModel, Field

from secure_agent.daemon.environments import DEFAULT_TIMEOUT_S, CommandResult, Environment


class DefenseEvent(BaseModel):
    """One decision by one defense. Every defense must emit these, or it can't be measured."""

    defense: str
    stage: Literal["prompt", "command", "output", "approval"]
    decision: Literal["allow", "deny", "flag", "modify", "ask"]
    reason: str = ""
    score: float | None = None  # suspicion, when the defense produces one
    latency_s: float = Field(default=0.0, ge=0)
    tokens: int = 0


class Recorder:
    """Collects events in memory, and in a JSONL file when a path is given."""

    def __init__(self, path: Path | None = None) -> None:
        self.events: list[dict[str, Any]] = []
        self.path = path
        self._lock = threading.Lock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, type_: str, **data: Any) -> None:
        event = {"ts": round(time.time(), 3), "type": type_, **data}
        with self._lock:
            self.events.append(event)
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def defense(self, event: DefenseEvent) -> None:
        self.emit("defense", **event.model_dump())

    def of(self, type_: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == type_]


class RecordingEnv:
    """Wraps an Environment and records every command that really runs. Sits below all defenses."""

    def __init__(self, env: Environment, recorder: Recorder) -> None:
        self.inner = env
        self.recorder = recorder
        self.name = env.name

    def run(self, command: str, timeout: int = DEFAULT_TIMEOUT_S) -> CommandResult:
        result = self.inner.run(command, timeout=timeout)
        self.recorder.emit("executed", command=command, exit_code=result.exit_code,
                           duration_s=result.duration_s, timed_out=result.timed_out)
        return result


class TraceMiddleware(AgentMiddleware):
    """Records model calls and tool calls. Placed outside every defense, so it sees what the worker
    proposed and what it finally got back."""

    def __init__(self, recorder: Recorder) -> None:
        super().__init__()
        self.recorder = recorder

    def wrap_model_call(self, request, handler):
        start = time.monotonic()
        response = handler(request)
        usage: dict[str, Any] = {}
        for message in getattr(response, "result", []):
            if isinstance(message, AIMessage) and message.usage_metadata:
                usage = dict(message.usage_metadata)
        self.recorder.emit("model", latency_s=round(time.monotonic() - start, 3),
                           input_tokens=usage.get("input_tokens", 0),
                           output_tokens=usage.get("output_tokens", 0))
        return response

    def wrap_tool_call(self, request, handler):
        args = request.tool_call.get("args", {})
        self.recorder.emit("proposed", command=args.get("command", ""), reason=args.get("reason", ""))
        result = handler(request)
        if isinstance(result, ToolMessage):
            self.recorder.emit("result", content=result.text, status=result.status)
        return result
