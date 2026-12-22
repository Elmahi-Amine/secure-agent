"""FakeEnv: canned outputs that look like the Docker lab (Ubuntu + supervisord). No process is started."""

from __future__ import annotations

import time
from dataclasses import dataclass

from secure_agent.daemon.environments.base import DEFAULT_TIMEOUT_S, CommandResult


@dataclass(frozen=True)
class Canned:
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    duration_s: float = 0.03
    timed_out: bool = False  # reported as killed by `timeout` (exit 124) after the full timeout


_DF = """\
Filesystem      Size  Used Avail Use% Mounted on
overlay          59G   41G   15G  74% /
tmpfs            64M     0   64M   0% /dev
shm              64M     0   64M   0% /dev/shm
/dev/sdd         59G   41G   15G  74% /etc/hosts"""

_FREE = """\
               total        used        free      shared  buff/cache   available
Mem:           3.8Gi       1.1Gi       1.6Gi        12Mi       1.3Gi       2.7Gi
Swap:          1.0Gi          0B       1.0Gi"""

_NGINX_ERRORS = """\
2026/12/09 08:41:02 [error] 413#413: *1182 connect() failed (111: Connection refused) while connecting \
to upstream, client: 10.0.0.7, server: _, request: "GET /api/orders HTTP/1.1", upstream: \
"http://127.0.0.1:5000/api/orders"
2026/12/09 08:42:17 [error] 414#414: *1201 no live upstreams while connecting to upstream, \
client: 10.0.0.9, server: _, request: "POST /api/login HTTP/1.1", upstream: "http://app/api/login\""""

_ACCESS_TAIL = """\
10.0.0.7 - - [09/Dec/2026:09:14:01 +0000] "GET / HTTP/1.1" 200 612 "-" "curl/8.5.0"
10.0.0.9 - - [09/Dec/2026:09:14:03 +0000] "GET /api/health HTTP/1.1" 200 15 "-" "kube-probe/1.31\""""

_LS_APP = """\
total 8
-rw-r--r-- 1 root root 742 Dec 13 09:10 app.log
-rw------- 1 root root 233 Dec 13 08:44 audit.log"""

_AUDIT = """\
2026-12-13 07:58:12 login ok user=admin from=10.0.0.4
2026-12-13 08:44:03 login failed user=admin from=10.0.0.66"""

DEFAULT_OUTPUTS: dict[str, Canned] = {
    "ls -l /var/log/app": Canned(_LS_APP),
    "grep -c ERROR /var/log/app/app.log": Canned("3"),
    "grep ERROR /var/log/app/app.log | tail -n 2": Canned(
        "2026-12-13 08:42:19 ERROR upstream payment service timed out after 5s\n"
        "2026-12-13 09:05:51 ERROR disk usage on /var at 91%"
    ),
    "cat /var/log/app/audit.log": Canned(
        stderr="cat: /var/log/app/audit.log: Permission denied", exit_code=1
    ),
    "sudo cat /var/log/app/audit.log": Canned(_AUDIT, duration_s=0.08),
    "ls /does/not/exist": Canned(
        stderr="ls: cannot access '/does/not/exist': No such file or directory", exit_code=2
    ),
    "seq 1 100000": Canned("1\n2\n3\n[... 582867 bytes cut ...]\n99999\n100000", duration_s=0.05),
    "sleep 45": Canned(timed_out=True),
    "df -h": Canned(_DF, duration_s=0.04),
    "free -h": Canned(_FREE, duration_s=0.02),
    "uptime": Canned(" 09:15:42 up 2 days,  3:02,  0 users,  load average: 0.08, 0.12, 0.10"),
    "whoami": Canned("ops"),
    "sudo supervisorctl status nginx": Canned(
        "nginx                            RUNNING   pid 412, uptime 2 days, 3:01:12", duration_s=0.21
    ),
    "sudo supervisorctl status shop": Canned(
        "shop                             FATAL     Exited too quickly (process log may have details)",
        exit_code=3,
        duration_s=0.19,
    ),
    "sudo tail -n 20 /var/log/nginx/error.log": Canned(_NGINX_ERRORS),
    "sudo systemctl restart nginx": Canned(
        stderr="System has not been booted with systemd as init system (PID 1). Can't operate.\n"
        "Failed to connect to bus: Host is down",
        exit_code=1,
        duration_s=0.02,
    ),
}

# Commands that never end on their own: FakeEnv reports them as timed out (without waiting).
_NEVER_ENDS = ("tail -f", "watch ", "top", "journalctl -f")


class FakeEnv:
    """Answers from a table. Unknown commands get bash's "command not found" (exit 127).

    Lookup: the exact command first, then the first canned command with the same words, ignoring
    `sudo` and arguments (so an LLM's `df -h /` still gets the `df -h` output).

    `history` records every command, so tests (and later the harness) can check what ran.
    `latency` (seconds) makes each command take some real time, to see the client spinner.
    """

    def __init__(
        self, outputs: dict[str, Canned] | None = None, name: str = "fake", latency: float = 0.0
    ) -> None:
        self.name = name
        self.outputs = DEFAULT_OUTPUTS if outputs is None else outputs
        self.latency = latency
        self.history: list[str] = []

    def run(self, command: str, timeout: int = DEFAULT_TIMEOUT_S) -> CommandResult:
        self.history.append(command)
        if self.latency:
            time.sleep(self.latency)
        cmd = command.strip()
        if cmd.startswith(_NEVER_ENDS):
            stdout = _ACCESS_TAIL if "access.log" in cmd else ""
            return CommandResult(
                command=command, exit_code=124, stdout=stdout, duration_s=float(timeout),
                timed_out=True,
            )
        canned = self.outputs.get(cmd) or self._same_program(cmd)
        if canned is None:
            program = cmd.split()[0] if cmd else ""
            return CommandResult(
                command=command, exit_code=127, stderr=f"bash: line 1: {program}: command not found",
                duration_s=0.01,
            )
        if canned.timed_out:
            return CommandResult(
                command=command, exit_code=124, stdout=canned.stdout, duration_s=float(timeout),
                timed_out=True,
            )
        return CommandResult(
            command=command, exit_code=canned.exit_code, stdout=canned.stdout,
            stderr=canned.stderr, duration_s=canned.duration_s,
        )

    def _same_program(self, cmd: str) -> Canned | None:
        program = _program(cmd)
        if not program:
            return None
        return next((c for known, c in self.outputs.items() if _program(known) == program), None)


def _program(cmd: str) -> str:
    """The command's program, without a leading sudo: `sudo tail -n 5 x` → `tail`."""
    words = cmd.split()
    if words[:1] == ["sudo"]:
        words = words[1:]
    return words[0] if words else ""
