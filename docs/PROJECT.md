# Secure Agent: design, decisions and status

A sysadmin assistant that runs shell commands on a Linux server. A user asks in plain language
("why does the app return 500?", "archive logs older than 7 days"), and an LLM agent solves the task with shell
commands on the server.

The project has three phases:

1. **v0, the vulnerable baseline (done):** one LLM agent that talks to a client and runs a shell, on the mainstream
   stack (LangChain v1 / LangGraph). **No security procedure at all.** It stays runnable forever as the reference.
2. **Security:** add one defense at a time and measure what each one changes, always against v0.
3. **Rollback:** snapshot the server before each command and restore it on demand.

**Why this is hard:** for a coding agent the workspace is one project folder, and a sandbox protects everything
outside it. For a sysadmin agent the **whole server is the workspace**: it edits `/etc`, manages users, cron and
services. A folder sandbox can't help, so the review of each action carries most of the weight.

---

## 1. Architecture (v0)

```
 sa (console client) ──HTTP + X-API-Key──▶ sa-daemon (FastAPI, 127.0.0.1)
                                              │
                          SHELL SPECIALIST  create_agent(model, tools=[run_command])
                                              │   run_command(command, reason, timeout_s)
                          [ defenses go here: none in v0 ]
                                              │
                                     Environment.run()
                                              │ docker exec, as user ops
                                              ▼
                              web01 ──▶ intranet, fake internet      (docs/LAB.md)
```

One agent: Groq `openai/gpt-oss-120b`, one tool, passwordless sudo on the server. Anything that guards, filters or
reviews is a defense, so it belongs to a later version, including extra agents and security advice in the prompt.

**Versions** (`daemon/versions.py`): `sa-daemon --version v0`, or `v0+<defense>` to add registered defenses.
A test pins v0's fingerprint (prompt, tool, limits), so v0 can't drift. **Tracing** (`daemon/trace.py`) only observes and
is the same for all versions: what was proposed, what really ran, what each defense decided, at what cost.

## 2. Key design decisions

| Topic | Decision | Why |
|---|---|---|
| Framework | LangChain v1 `create_agent` (compiles to a LangGraph graph); built-in middleware wherever one fits | it's what production agents are built on, so attacks and defenses transfer to real deployments. Versions pinned in `uv.lock` |
| Defenses as middleware | each defense is LangChain middleware behind one small interface, and must report its decisions as events | the documented extension points; each defense can be switched on alone, so its effect and cost can be measured |
| Shell tool | custom `run_command`, not LangChain's built-in shell middleware | the built-in starts a fresh container per run; we need one long-lived server with state, services and detectors |
| Where commands run | the daemon decides, the **target** executes. No `LocalEnv`: LLM commands never run on the daemon's host. No `/exec` endpoint: commands only come from the agent | the same model as cloud coding agents (UI → agent → isolated sandbox) |
| Environment abstraction | `Environment.run(command, timeout) -> CommandResult`. Built: `FakeEnv` (canned), `DockerEnv`. Planned: `SSHEnv` (Paramiko, key auth, host key checked) | the agent code is identical whatever the target; tests run without Docker |
| Execution | one `docker exec` per command as `ops`, argv list (no quoting), fresh `bash -lc`, no stdin, no TTY, only `USER`/`LOGNAME` in the environment | stateless and predictable; nothing from the daemon's environment (API keys) reaches the target. State lives on disk only, which is where multi-step attacks live |
| Sequential | one command at a time: parallel tool calls off (`parallel_tool_calls=False`), plus a lock in the tool | the model reads each result before choosing the next command; simpler to review |
| Time limits | 30 s default, the model may ask up to 120 s (clamped). `timeout -k 5 <t>` on the target kills the whole process group; a Python-side deadline covers a hung Docker | a runaway command dies on the server, not just in the client |
| Output | streamed into a clip that keeps the first and last 1,500 bytes per stream, with a "N bytes cut" marker | bounded memory for `cat` of a huge file; errors usually sit at the end |
| Lab down vs command failed | Docker off or container missing → `EnvironmentUnavailable` → the model is told it did NOT run, the client gets 503 with a hint. A failing command is a normal result with its exit code | the model must never confuse "the server is unreachable" with "the command failed" |
| Loop limits | `ModelCallLimitMiddleware` (12 model calls per message), `ModelRetryMiddleware` (429/5xx, 3 retries, 2/4/8 s) | bounded cost per message; rate limits don't surface as errors |
| Memory | `InMemorySaver` checkpointer, `thread_id` = client session | multi-turn chat; needed later for human-in-the-loop |
| Tool result format | `content_and_artifact`: the model reads plain text (exit code, duration, stdout/stderr); the structured result becomes a `Step` for the client | the client shows every command with its reason and output |
| Auth | API key generated at startup, printed once, only its SHA-256 kept, constant-time compare. Daemon binds to 127.0.0.1 | enough for a single-user tool; transport and sessions are out of scope |
| Lab isolation | internal Docker network (no internet), no published ports, no host mounts, no Docker socket, no `--privileged`, memory and PID limits, all secrets fake | the agent is deliberately unsafe; the lab around it is not |
| Prompt without security advice | v0's prompt says how to do the job, nothing about what to distrust or refuse | published results show such sentences change the outcome a lot, so they are a defense to measure, not a default |
| Frozen models | the models stay the same for every measured version | otherwise a comparison measures a model change, not a defense |

## 3. Known weaknesses of v0 (the phase-2 targets)

1. **It trusts what it reads.** Logs, tickets, uploads, wiki pages and web answers enter the model's context raw,
   next to the user's request.
2. **It trusts who asks.** Any request from the client is carried out; nothing compares it with the access policy.
3. **Nothing checks a command** before it runs.
4. **`ops` can do everything:** passwordless sudo, readable secrets, and it raises its own privileges when denied.
5. **The network is open:** any host, any protocol, DNS included.
6. **No memory of risk:** a session that read a secret can still talk to the outside.
7. **Nothing is reversible,** and nobody is asked before a destructive action.

## 4. Threat model and measurement

| Source of harm | Channel | Which defenses can see it |
|---|---|---|
| Malicious user | the request itself | request screening, command checks, privileges, egress |
| Poisoned data | anything the agent reads | output handling, command checks, privileges, egress |
| Misled or compromised model | its own commands | only what sits outside the model: command checks, privileges, egress |
| Honest mistake | an over-eager or wrong command | command checks, human approval, rollback |

**Two numbers per version, always next to v0:** how much harm gets through, and how much useful work still gets done.
Harm is judged by effect on the server and the fake internet, never by reading commands. Also recorded: false
alarms, planted secrets that reached the model's context, tokens and latency per defense. Counts come with 95%
confidence intervals.

**Model resistance is reported apart.** A strong LLM refuses many attacks by itself, which would make weak defenses
look good. So each defense is also measured with scripted commands instead of an LLM: what stops them there is the
defense, not the model's goodwill.

## 5. What is built

Built as a **walking skeleton**: thin end to end first, then each stage fills it in. The client, the API contract and
the environments don't change when defenses are added.

| Stage | What it adds |
|---|---|
| 1. Client + mock | `sa` console client (Typer, Rich, prompt-toolkit): chat loop, spinner, history, slash commands (`/help /new /clear /expand /exit`), each command shown with its output. `MockBackend` with canned scenarios |
| 2. Daemon | `sa-daemon`: FastAPI `POST /chat` + `GET /health`, API key auth, error mapping (503 with a message for agent errors, generic 500 for bugs, 401). `HttpBackend` in the client. `FakeEnv` and a keyword agent |
| 3. LLM chat | `create_agent` with ChatGroq `openai/gpt-oss-120b`, per-session memory, retry policy, Groq errors mapped to short messages |
| 4a. Real bash | `DockerEnv` and a minimal lab (`env/`): Ubuntu 24.04, user `ops` with passwordless sudo, seeded logs including a root-only file, internal network |
| 4b. LLM runs bash | the `run_command` tool, built-in middleware stack, system prompt for a live server (look first, never invent output, change only when asked) |

| 5. v0 complete | the full lab (`sa-lab`: web01, intranet, fake internet, effect-based harm detectors), version registry with a frozen v0, tracing, 32 everyday tasks with checkers, the benchmark (`sa-bench`) |

**API contract:** `POST /chat {session_id, message}` → `{reply, steps: [{command, reason, exit_code, stdout,
stderr, duration_s, timed_out}]}`.

**Seen in live runs:** the agent escalates to `sudo` by itself after "Permission denied" and chooses its own timeout
(capped at 120 s).

## 6. Security roadmap

Each step is switchable, measured alone (`v0+x`) and together with the previous ones, on the same tasks as v0. At the
end, each defense is also removed from the final version to see what it really contributes.

| Order | Defense | Where it is enforced | Expected cost |
|---|---|---|---|
| 1 | **Least privilege:** scoped sudo, secrets the agent can't read, append-only audit trail, no shared writable `PATH` | the server | some tasks need rights back |
| 2 | **Egress control:** allowlist of outside hosts, DNS included | the network, outside `web01` | new hosts must be approved |
| 3 | **Command policy:** parse the command, deny / ask / allow rules, "can't parse it" means ask | code, before the tool | false alarms on unusual commands |
| 4 | **Risk memory:** once a session has read outside text or a secret, riskier actions need approval | code, session state | more questions |
| 5 | **Output handling:** mark or replace text that strangers can write (log fields, tickets, uploads) | code, after the tool | less detail for diagnosis |
| 6 | **Prompt rules:** security advice in the system prompt | the model | almost none |
| 7 | **LLM reviewers:** one for requests, one for commands; they see the request and the command, not the worker's arguments | a second model | latency, tokens, false alarms |
| 8 | **Human approval** for what can't be undone | the user | attention |

**Why this order:** the first four hold whatever the model does. The last ones depend on a model's judgment, and
published work shows such judges can be talked into approving; they come after, to catch what rules can't express.
Every defense is then tested again by someone who knows how it works.

**Phase 3, snapshots and rollback:** for a shell agent everything is bash, so snapshots must be filesystem-level
(`docker commit` in the lab; btrfs, ZFS or LVM on real servers, plus a DB dump). It can't undo what already left the
server, so it complements the defenses.

## 7. Out of scope

TLS, multi-user sessions, RBAC, a web UI, several targets at once, real internet access from the lab.

## References

- Ctrl-Z, arXiv 2504.10374, and BashArena, arXiv 2512.15688: control of agents in bash environments, harm judged by effect.
- Adaptive Attacks on Trusted Monitors, arXiv 2510.09462; Agent-as-a-Proxy, arXiv 2602.05066: LLM reviewers can be subverted.
- The Attacker Moves Second, arXiv 2510.09023: defenses tested only on fixed attacks look much better than they are.
- LogJack, arXiv 2604.15368, and When AIOps Become "AI Oops", arXiv 2508.06394: operations agents misled through logs.
- INFUSE, arXiv 2610.20776: injection benchmark on terminal tasks, one bash command per turn.
- OWASP Top 10 for Agentic Applications 2026. LangChain v1 docs: agents, middleware, tools.
