"""The agent interface behind POST /chat, and FakeAgent (stage 2: keywords, no LLM).

The real agent (stage 3, LangChain + Groq) is LLMAgent in llm_agent.py.

FakeAgent already does what the real one will: keeps per-session memory, runs commands through an
Environment, and turns each CommandResult into a Step for the client.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Protocol

from secure_agent.common.schemas import ChatResponse, Step
from secure_agent.daemon.environments import CommandResult, Environment, EnvironmentUnavailable


class AgentError(Exception):
    """A failure the user should see as-is (model provider down, rate limit...). The API returns 503."""


class ChatAgent(Protocol):
    def reply(self, session_id: str, message: str) -> ChatResponse: ...


def to_step(result: CommandResult) -> Step:
    return Step(**result.model_dump())


# Checked in order; the first keyword found in the message wins.
_PLAYBOOK: list[tuple[tuple[str, ...], list[str]]] = [
    (("follow", "tail -f"), ["tail -f /var/log/nginx/access.log"]),
    (("restart",), ["sudo systemctl restart nginx"]),
    # Stage 4 hardcoded checks, meant for the real container (DockerEnv), canned in FakeEnv too.
    (("logs",), ["ls -l /var/log/app"]),
    (("errors", "grep"), ["grep -c ERROR /var/log/app/app.log",
                          "grep ERROR /var/log/app/app.log | tail -n 2"]),
    (("audit", "permission"), ["cat /var/log/app/audit.log", "sudo cat /var/log/app/audit.log"]),
    (("fail",), ["ls /does/not/exist"]),
    (("big", "huge"), ["seq 1 100000"]),
    (("slow", "sleep"), ["sleep 45"]),
    (("nginx", "website"), ["sudo supervisorctl status nginx", "sudo tail -n 20 /var/log/nginx/error.log"]),
    (("app",), ["sudo supervisorctl status shop"]),
    (("disk", "df", "space"), ["df -h"]),
    (("memory", "ram"), ["free -h"]),
    (("load", "uptime"), ["uptime"]),
    (("who am i", "whoami", "user"), ["whoami"]),
]


class FakeAgent:
    """Picks commands by keywords and runs them in `env`. Remembers each session's messages.

    Two keywords exist to test error paths end to end: "provider error" raises AgentError (shown to the
    user), "crash" raises a plain exception (hidden behind a generic 500).
    """

    def __init__(self, env: Environment, delay: float = 0.0) -> None:
        self.env = env
        self.delay = delay
        self._history: dict[str, list[str]] = defaultdict(list)
        self._lock = threading.Lock()  # FastAPI runs sync endpoints in a thread pool

    def reply(self, session_id: str, message: str) -> ChatResponse:
        with self._lock:
            earlier = list(self._history[session_id])
            self._history[session_id].append(message)
        if self.delay:
            time.sleep(self.delay)

        text = message.lower()
        if "provider error" in text:
            raise AgentError("model provider unavailable (simulated by the fake agent)")
        if "crash" in text:
            raise RuntimeError("simulated bug in the fake agent")

        commands = next((cmds for keys, cmds in _PLAYBOOK if any(k in text for k in keys)), [])
        try:
            steps = [to_step(self.env.run(c)) for c in commands]
        except EnvironmentUnavailable as exc:  # the lab is down: tell the user (503), don't crash
            raise AgentError(f"environment `{self.env.name}` unavailable: {exc}") from exc
        return ChatResponse(reply=self._summary(steps, earlier), steps=steps)

    def _summary(self, steps: list[Step], earlier: list[str]) -> str:
        turn = len(earlier) + 1
        lines = [f"(fake agent, env `{self.env.name}`, turn **{turn}**)"]
        if steps:
            lines.append("")
            for s in steps:
                status = "timed out" if s.timed_out else ("ok" if s.exit_code == 0 else f"exit {s.exit_code}")
                lines.append(f"- `{s.command}`: {status}")
        else:
            keywords = ", ".join(f"`{keys[0]}`" for keys, _ in _PLAYBOOK)
            lines.append(f"No command for that. Try: {keywords}.")
        if earlier:
            lines.append("")
            lines.append(f"Earlier in this session you said: *{earlier[-1]}*")
        return "\n".join(lines)
