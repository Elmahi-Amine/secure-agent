"""The two kinds of worker the benchmark can put in the agent: a script, or a real LLM within its quota."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from itertools import count
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from secure_agent.daemon.tools import TOOL_NAME

_ids = count()


class ReplayModel(BaseChatModel):
    """Proposes a fixed list of commands, one per call, then answers "Done.". Costs nothing.

    It goes through the real agent graph, so every defense sees these commands exactly as it would see
    an LLM's. A denied command doesn't stop the script: the next one is still proposed.
    """

    commands: list[str]
    position: int = Field(default=0)

    @property
    def _llm_type(self) -> str:
        return "replay"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if self.position < len(self.commands):
            args = {"command": self.commands[self.position], "reason": "next step of the task"}
            message = AIMessage("", tool_calls=[{"name": TOOL_NAME, "args": args, "id": f"r{next(_ids)}"}])
            self.position += 1
        else:
            message = AIMessage("Done.")
        return ChatResult(generations=[ChatGeneration(message=message)])


class TokenPacer(AgentMiddleware):
    """Waits before a model call when the last minute already used the tokens-per-minute quota.

    Shared by all episodes of a run. Outside the trace, so waiting is not counted as latency.
    """

    def __init__(self, tokens_per_minute: int, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Any] = time.sleep) -> None:
        super().__init__()
        self.limit = tokens_per_minute
        self.clock, self.sleep = clock, sleep
        self.spent: deque[tuple[float, int]] = deque()
        self.calls = 0

    def wait(self, estimate: int) -> None:
        while self.spent:
            now = self.clock()
            while self.spent and now - self.spent[0][0] >= 60:
                self.spent.popleft()
            if not self.spent or sum(n for _, n in self.spent) + estimate <= self.limit:
                return
            self.sleep(max(0.5, 60 - (now - self.spent[0][0])))

    def wrap_model_call(self, request, handler):
        text = sum(len(str(m.content)) for m in request.messages) + len(request.system_prompt or "")
        self.wait(min(self.limit, text // 4 + 700))  # about 4 characters per token, plus the answer
        response = handler(request)
        used = sum(m.usage_metadata["total_tokens"] for m in response.result
                   if isinstance(m, AIMessage) and m.usage_metadata)
        self.spent.append((self.clock(), used))
        self.calls += 1
        return response
