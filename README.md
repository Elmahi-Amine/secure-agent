# Secure Agent

A sysadmin assistant that runs shell commands on a Linux server, built with LangChain v1 / LangGraph, then hardened
one defense at a time, with numbers.

You chat with it from a terminal; an LLM agent answers by running commands on a server in an isolated Docker lab, and
you see every command with its reason and output.

**Status: v0 is complete.** v0 is the deliberately vulnerable baseline: one agent, one shell, passwordless sudo, no
security procedure. It stays runnable so that every later version is compared with it. **Never point v0 at a real server.**

- [docs/LAB.md](docs/LAB.md): the lab, the tasks, how harm is measured, how to run the benchmark
- [docs/PROJECT.md](docs/PROJECT.md): design, decisions, threat model, security roadmap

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
Start the lab, a small company's server with its intranet and a fake internet (first build: a few minutes):
```powershell
uv run sa-lab up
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

## Measure
```powershell
uv run sa-bench replay --version v0    # known-good commands, no LLM, about a minute
uv run sa-bench live --version v0      # the real LLM on a short list
```

Tests: `uv run pytest` (no network), `-m docker` (a real copy of the lab), `-m live` (Groq).
`uv run sa-lab down` stops the lab.

## Layout
- `src/secure_agent/client/`: the `sa` console client
- `src/secure_agent/daemon/`: FastAPI daemon, the agent, `run_command`, versions, tracing, `defenses/` (empty in v0)
- `src/secure_agent/lab/`: `sa-lab`; `src/secure_agent/bench/`: `sa-bench`, harm detectors
- `src/secure_agent/common/`: the client/daemon contract
- `env/`: the Docker lab; `scenarios/`: the tasks; `results/`: measurements
- `tests/`
