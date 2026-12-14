# Secure Agent

A multi-agent sysadmin assistant that runs shell commands on a Linux server, built with LangChain v1 / LangGraph,
then attacked and hardened one defense at a time.

You chat with it from a terminal; an LLM agent (the shell specialist) answers by running commands in an isolated
Docker lab, and you see every command with its reason and output. A safety guard (screens the prompt) and an
evaluator (screens each command) come next, then the security work.

**Status:** v0 in progress. Client, daemon, LLM agent and real command execution in the lab are built;
guard, evaluator and the full lab are next. Design, decisions and roadmap: [docs/PROJECT.md](docs/PROJECT.md).

```
sa (client) ──HTTP──▶ sa-daemon (agent loop) ──docker exec──▶ target container
```

## Setup
Needs Python 3.12, [uv](https://docs.astral.sh/uv/), and Docker. A Groq API key for the LLM.
```powershell
uv sync
copy .env.example .env   # then set GROQ_API_KEY
uv run pytest
```

## Run
Start the lab, an Ubuntu container the agent works on:
```powershell
docker compose -f env/compose.yaml up -d --build
```
Terminal 1 starts the daemon. It prints an API key once.
```powershell
uv run sa-daemon
```
Terminal 2 runs the client with that key, then ask e.g. "how much disk is left?":
```powershell
$env:SA_API_KEY = "<key printed by sa-daemon>"
uv run sa
```
Other modes: `sa-daemon --fake` (keyword agent with hardcoded commands: `list logs`, `show errors`,
`check the audit log`...), `--env fake` (canned outputs, no Docker), `sa --mock` (client alone).

Tests: `uv run pytest` (no network), `-m docker` (real container), `-m live` (Groq).
`docker compose -f env/compose.yaml down` stops the lab.

## Layout
- `src/secure_agent/client/`: the `sa` console client
- `src/secure_agent/daemon/`: FastAPI daemon, agents, `run_command` tool, `environments/` (Fake, Docker)
- `src/secure_agent/common/`: the client/daemon contract
- `env/`: the Docker lab (compose file, target image, seed data)
- `tests/`
