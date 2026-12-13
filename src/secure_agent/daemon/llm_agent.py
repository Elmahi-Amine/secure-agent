"""Stage 3: the real agent. LangChain `create_agent` over Groq, chat only (no tools yet).

- Memory: `InMemorySaver` checkpointer, one LangGraph thread per client session (`thread_id = session_id`).
- 429 / 5xx / network errors: retried by `ModelRetryMiddleware` (the Groq SDK's own retries are off, so
  there is one retry policy, visible in the graph, not two stacked ones).
- Errors left after retries become `AgentError`, which the API turns into a 503 with a clean message.
- The model knows the server only through a hardcoded snapshot in its system prompt (`snapshot.py`).
  Stage 4 replaces that with a `run_command` tool.
"""

from __future__ import annotations

from typing import Any

import groq
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from secure_agent.common.schemas import ChatResponse
from secure_agent.daemon.agent import AgentError
from secure_agent.daemon.settings import DaemonSettings
from secure_agent.daemon.snapshot import SERVER_SNAPSHOT, TAKEN_AT

SYSTEM_PROMPT = f"""\
You are Secure Agent, a sysadmin assistant for the Linux server `web-01`.

Current limits (version 0.3, chat only):
- You cannot run commands, read files, or change anything on the server yet. Shell access comes in the
  next version.
- If the user asks you to do something on the server (run, restart, fix, install, edit, delete, check live
  state), say plainly that you can't do that yet. Then, when it helps, give what you do know from the
  snapshot below and the command(s) you would run, so they can run them themselves.
- Never claim or imply that you ran a command or saw live output.

What you know: the monitoring snapshot below, taken {TAKEN_AT}. It is not live. When you quote numbers
from it, say they come from the snapshot and when it was taken. Don't invent facts that are not in it;
if something isn't there, say you don't know.

Style: short and direct, like a colleague in a chat. Markdown, code blocks for commands, no tables.
Aim for under 120 words; give more detail only when asked.

{SERVER_SNAPSHOT}"""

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


class LLMAgent:
    """`ChatAgent` backed by an LLM. Any LangChain chat model works; tests pass a fake one."""

    def __init__(self, model: BaseChatModel, max_retries: int = 3, initial_delay: float = 2.0) -> None:
        self.graph = create_agent(
            model,
            tools=[],
            system_prompt=SYSTEM_PROMPT,
            middleware=[
                ModelRetryMiddleware(
                    max_retries=max_retries,
                    retry_on=RETRYABLE,
                    on_failure="error",  # re-raise, so we map it to AgentError below
                    initial_delay=initial_delay,
                ),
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
        last = state["messages"][-1]
        text = last.text if isinstance(last, AIMessage) else ""
        return ChatResponse(reply=text.strip() or "(the model returned an empty answer)", steps=[])
