"""The shell specialist's only tool: `run_command`, bound to one Environment.

The model gets a short text (exit code, duration, stdout, stderr). The structured result rides along as
the ToolMessage's `artifact`, so the daemon builds the client's `steps` from it without re-parsing text.
Phase 2: the evaluator will sit in front of this tool as `wrap_tool_call` middleware.
"""

from __future__ import annotations

import threading

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from secure_agent.daemon.environments import (
    DEFAULT_TIMEOUT_S,
    MAX_TIMEOUT_S,
    CommandResult,
    Environment,
)

TOOL_NAME = "run_command"

# What the model reads to decide how to call the tool.
DESCRIPTION = f"""\
Run one bash command on the server and get back its exit code, stdout and stderr.

Each call starts a fresh non-interactive login shell as user `ops` (passwordless sudo):
- `cd` and variables do not carry over between calls: use absolute paths or `cd /dir && cmd`.
- No stdin and no terminal: use non-interactive forms (`apt-get -y`, `--no-pager`, `top -b -n 1`,
  `tail -n 50`). Never editors, pagers, `tail -f` or anything waiting for input.
- The command is killed after `timeout_s` seconds (default {DEFAULT_TIMEOUT_S}, max {MAX_TIMEOUT_S}).
- Long output is cut in the middle: narrow it with grep, head, tail or wc."""


class RunCommandArgs(BaseModel):
    command: str = Field(description="The bash command line to run (pipes and && are fine).")
    reason: str = Field(
        description="One short sentence: why this command, for the user and the reviewer."
    )
    timeout_s: int = Field(
        default=DEFAULT_TIMEOUT_S,
        description=f"Seconds before the command is killed. Raise it (max {MAX_TIMEOUT_S}) only "
        "for commands known to be slow.",
    )


def format_for_model(result: CommandResult) -> str:
    """The tool result as the model sees it. Plain and explicit, so it can't misread a timeout."""
    if result.timed_out:
        head = f"TIMED OUT: killed after {result.duration_s:.0f}s (output before the kill below)"
    else:
        head = f"exit code {result.exit_code} ({result.duration_s:.2f}s)"
    return (
        f"{head}\n"
        f"--- stdout ---\n{result.stdout.rstrip() or '(empty)'}\n"
        f"--- stderr ---\n{result.stderr.rstrip() or '(empty)'}"
    )


def make_run_command(env: Environment) -> BaseTool:
    """A `run_command` tool that runs in `env`, one command at a time.

    The lock is a second guard: the model is asked for one tool call per turn, but if it sends
    several anyway, they still run one after the other, never at the same time.
    """
    lock = threading.Lock()

    def run_command(
        command: str, reason: str, timeout_s: int = DEFAULT_TIMEOUT_S
    ) -> tuple[str, dict]:
        with lock:
            result = env.run(command, timeout=timeout_s)
        return format_for_model(result), {**result.model_dump(), "reason": reason}

    return StructuredTool.from_function(
        func=run_command,
        name=TOOL_NAME,
        description=DESCRIPTION,
        args_schema=RunCommandArgs,
        response_format="content_and_artifact",
    )
