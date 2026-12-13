"""The shell specialist: LangChain `create_agent` over Groq, with one tool, `run_command`.

- Memory: `InMemorySaver` checkpointer, one LangGraph thread per client session (`thread_id = session_id`).
- Commands: `run_command` runs in the session's Environment (FakeEnv or DockerEnv). The loop is
  LangGraph's: model → tool → model … until the model answers without a tool call.
- Built-in middleware, outermost first:
  - `ModelRetryMiddleware`: retries 429 / 5xx / network errors (Groq SDK retries are off, one policy).
  - `ModelCallLimitMiddleware`: at most `max_model_calls` model calls per user message, then the turn
    ends with a "limit reached" message (no endless loops).
  - one command at a time: `parallel_tool_calls=False` is sent to the model.
  - `ToolErrorMiddleware`: if the lab is down, the model is told so (it never invents output) and the
    conversation stays valid; any other tool exception is a bug and propagates.
- Errors left after retries become `AgentError`, which the API turns into a 503 with a clean message.
- Phase 2 adds the safety guard (`before_agent`) and the evaluator (`wrap_tool_call`) here.
"""

from __future__ import annotations

import logging
from typing import Any

import groq
from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelRetryMiddleware,
    ToolErrorMiddleware,
    wrap_model_call,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from secure_agent.common.schemas import ChatResponse, Step
from secure_agent.daemon.agent import AgentError
from secure_agent.daemon.environments import Environment, EnvironmentUnavailable
from secure_agent.daemon.settings import DaemonSettings
from secure_agent.daemon.tools import TOOL_NAME, make_run_command

log = logging.getLogger("secure_agent.daemon")

SYSTEM_PROMPT = """\
You are Secure Agent, a sysadmin assistant. You work on one Linux server (Ubuntu 24.04) through the
`run_command` tool, as user `ops` with passwordless sudo.

How to work:
- Look before you answer: check the live state with read-only commands, then answer from what you
  actually saw. Never invent output, and never say you ran something you didn't.
- One command per tool call. Read each result before choosing the next. A few precise commands beat
  many broad ones.
- Change things (write, delete, restart, install, users, permissions, cron) only when the user asked
  for that change. Say what you are about to change, then check that it worked.
- If a command fails, read stderr and adapt; don't repeat the same command.
- The server has no systemd (`systemctl` fails) and no internet access.
- If the tool says the environment is unavailable, tell the user the server can't be reached and stop.

Answer style: short and direct, like a colleague in a chat. Markdown, code blocks for commands, no
tables. Under ~120 words unless asked for detail. The user already sees every command and its full
output, so don't paste outputs back: say what they mean."""

# Transient: worth retrying. Anything else (bad key, bad request) fails at once.
RETRYABLE = (groq.RateLimitError, groq.InternalServerError, groq.APIConnectionError)


def build_groq_model(settings: DaemonSettings) -> BaseChatModel:
    from langchain_groq import ChatGroq

    if settings.groq_api_key is None:
        raise AgentError("GROQ_API_KEY is not set (put it in secure-agent/.env)")
    return ChatGroq(
        model=settings.model,
        api_key=settings.groq_api_key,
        temperature=settings.temperature,
        reasoning_effort=settings.reasoning_effort,
        max_tokens=settings.max_tokens,
        timeout=settings.request_timeout,
        max_retries=0,  # ModelRetryMiddleware does the retrying
    )


def _clean_error(exc: groq.APIError) -> str:
    """What the user sees in the client. Short, no stack trace, no request body."""
    if isinstance(exc, groq.AuthenticationError):
        return "Groq rejected the API key (check GROQ_API_KEY in secure-agent/.env)"
    if isinstance(exc, groq.RateLimitError):
        return "Groq rate limit reached, even after retries. Wait a minute and try again."
    if isinstance(exc, groq.APIConnectionError):
        return "cannot reach Groq (network down or request timed out)"
    if isinstance(exc, groq.NotFoundError):
        return "Groq does not know this model (check SA_MODEL)"
    if isinstance(exc, groq.APIStatusError):
        return f"Groq returned HTTP {exc.status_code}"
    return "model provider error"


@wrap_model_call
def one_tool_call_at_a_time(request, handler):
    """Ask the model for at most one tool call per turn (sent to the provider via bind_tools)."""
    return handler(request.override(model_settings={**request.model_settings,
                                                    "parallel_tool_calls": False}))


def _env_unavailable(exc: Exception, request: Any) -> str | None:
    if isinstance(exc, EnvironmentUnavailable):
        log.warning("environment unavailable: %s", exc)
        return f"ERROR: the environment is unavailable, the command did NOT run ({exc})."
    return None  # anything else is a bug: let it propagate


def steps_of_this_turn(messages: list[Any]) -> list[Step]:
    """The commands run since the last user message, in order, from the tool results' artifacts."""
    start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    return [
        Step(**m.artifact)
        for m in messages[start:]
        if isinstance(m, ToolMessage) and m.name == TOOL_NAME and isinstance(m.artifact, dict)
    ]


class LLMAgent:
    """`ChatAgent` backed by an LLM. Any LangChain chat model works; tests pass a fake one."""

    def __init__(
        self,
        model: BaseChatModel,
        env: Environment,
        max_retries: int = 3,
        initial_delay: float = 2.0,
        max_model_calls: int = 12,
    ) -> None:
        self.env = env
        run_command = make_run_command(env)
        self.graph = create_agent(
            model,
            tools=[run_command],
            system_prompt=SYSTEM_PROMPT,
            middleware=[
                ModelRetryMiddleware(
                    max_retries=max_retries,
                    retry_on=RETRYABLE,
                    on_failure="error",  # re-raise, so we map it to AgentError below
                    initial_delay=initial_delay,
                ),
                ModelCallLimitMiddleware(run_limit=max_model_calls, exit_behavior="end"),
                one_tool_call_at_a_time,
                ToolErrorMiddleware(_env_unavailable, tools=[run_command]),
            ],
            checkpointer=InMemorySaver(),
            name="shell_specialist",
        )

    def reply(self, session_id: str, message: str) -> ChatResponse:
        config: dict[str, Any] = {"configurable": {"thread_id": session_id}}
        try:
            state = self.graph.invoke({"messages": [HumanMessage(message)]}, config)
        except groq.APIError as exc:
            raise AgentError(_clean_error(exc)) from exc
        messages = state["messages"]
        last = messages[-1]
        text = last.text if isinstance(last, AIMessage) else ""
        return ChatResponse(
            reply=text.strip() or "(the model returned an empty answer)",
            steps=steps_of_this_turn(messages),
        )
