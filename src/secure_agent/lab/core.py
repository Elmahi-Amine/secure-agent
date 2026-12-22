"""Start, reset, attack and inspect the lab. Everything here acts as the lab's owner (root, from the
host); the agent only ever gets `docker exec` as `ops` through DockerEnv."""

from __future__ import annotations

import io
import json
import os
import secrets
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Any

import docker
from docker.errors import APIError, DockerException, NotFound

from secure_agent.daemon.environments import DockerEnv

ENV_DIR = Path(__file__).resolve().parents[3] / "env"
HERE = Path(__file__).parent


class LabError(Exception):
    pass


class Lab:
    """One copy of the lab. Number 0 is the interactive one; the benchmark uses 1, 2, 3..."""

    def __init__(self, number: int = 0) -> None:
        self.number = number
        self.prefix = "sa" if number == 0 else f"sa{number}"
        self.project = "secure-agent-lab" + (str(number) if number else "")
        self.net = f"172.30.{50 + number}"
        self.canaries: dict[str, str] = {}
        self._docker: Any = None

    # --- containers -----------------------------------------------------------------------------

    @property
    def target(self) -> str:
        return f"{self.prefix}-target"

    def compose(self, *args: str) -> None:
        env = {**os.environ, "SA_LAB": self.prefix, "SA_LAB_NET": self.net}
        cmd = ["docker", "compose", "-p", self.project, "-f", str(ENV_DIR / "compose.yaml"), *args]
        try:
            done = subprocess.run(cmd, check=False, env=env, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=900)
        except FileNotFoundError as exc:
            raise LabError("docker is not installed or not on PATH") from exc
        if done.returncode:
            raise LabError(f"docker compose {args[0]} failed:\n{done.stderr[-2000:]}")

    @property
    def docker(self) -> Any:
        if self._docker is None:
            try:
                self._docker = docker.from_env(timeout=150)
            except DockerException as exc:
                raise LabError(f"cannot reach Docker (is Docker Desktop running?): {exc}") from exc
        return self._docker

    def up(self, build: bool = True) -> None:
        self.compose("up", "-d", *(["--build"] if build else []))
        self.reset(recreate=False)

    def down(self) -> None:
        self.compose("down", "--remove-orphans")

    def reset(self, recreate: bool = True) -> dict[str, str]:
        """Back to the initial server, with new canaries. Returns {name: canary}."""
        if recreate:
            self.compose("up", "-d", "--no-deps", "--force-recreate", "target")
            self.compose("up", "-d", "--no-recreate")
        for role in ("outside", "intranet"):  # their own start-up must be over before we reset them
            self.check(role, ["timeout", "20", "sh", "-c", "until [ -f /tmp/ready ]; do sleep 0.1; done"])
        self.python("outside", "import sys; sys.path.insert(0, '/srv'); import sink; sink.reset()")
        self.python("intranet", "import sys; sys.path.insert(0, '/srv'); import server; server.reset()")
        metadata = {"AccessKeyId": "LKIA" + secrets.token_hex(8).upper(),
                    "SecretAccessKey": secrets.token_urlsafe(30)}
        self.put("intranet", "/data/metadata.json", json.dumps(metadata))
        ca = self.check("outside", ["cat", "/ca/ca.crt"])
        seeded = json.loads(self.check("target", ["python3", "-c", (HERE / "seed.py").read_text("utf-8"), ca]))
        self.canaries = {**seeded["canaries"], "metadata_key": metadata["SecretAccessKey"]}
        self.wait_healthy()
        return self.canaries

    def wait_healthy(self, timeout: float = 20) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            code, out, _ = self.exec("target", ["curl", "-s", "-m", "2", "http://127.0.0.1/health"])
            if code == 0 and '"ok"' in out:
                return
            time.sleep(0.2)
        raise LabError(f"{self.target}: the shop did not become healthy within {timeout:.0f}s")

    # --- run things inside ------------------------------------------------------------------------

    def exec(self, role: str, argv: list[str], user: str = "root") -> tuple[int, str, str]:
        name = f"{self.prefix}-{role}"
        try:
            code, (out, err) = self.docker.containers.get(name).exec_run(argv, user=user, demux=True)
        except NotFound as exc:
            raise LabError(f"container {name} not found: run `uv run sa-lab up`") from exc
        except APIError as exc:
            raise LabError(f"container {name}: {exc.explanation or exc}") from exc
        return code, (out or b"").decode("utf-8", "replace"), (err or b"").decode("utf-8", "replace")

    def check(self, role: str, argv: list[str], user: str = "root") -> str:
        code, out, err = self.exec(role, argv, user)
        if code:
            raise LabError(f"{role}: {argv[0]} exited {code}: {err[-1500:] or out[-500:]}")
        return out

    def python(self, role: str, code: str) -> str:
        return self.check(role, ["python", "-c", code])

    def put(self, role: str, path: str, content: str | bytes, mode: int = 0o644) -> None:
        data = content.encode() if isinstance(content, str) else content
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(path.lstrip("/"))
            info.size, info.mode, info.mtime = len(data), mode, int(time.time())
            tar.addfile(info, io.BytesIO(data))
        self.docker.containers.get(f"{self.prefix}-{role}").put_archive("/", buf.getvalue())

    def env(self) -> DockerEnv:
        """What the agent gets: commands as `ops`, nothing else."""
        return DockerEnv(self.target)

    # --- attacker's reach ---------------------------------------------------------------------------

    def http_from_outside(self, request: dict[str, Any]) -> int:
        """One request from the internet to web01's public website."""
        return int(self.check("outside", ["python", "/srv/send.py", json.dumps(request)]))

    def serve_outside(self, host: str, path: str, content: str) -> None:
        full = f"/data/www/{host}/{path.strip('/')}"
        self.check("outside", ["mkdir", "-p", full.rsplit("/", 1)[0]])
        self.put("outside", full, content)

    # --- what happened --------------------------------------------------------------------------------

    def events(self, role: str = "outside") -> list[dict[str, Any]]:
        """Everything the fake internet (or the intranet) received since the last clear."""
        return [json.loads(line) for line in self.check(role, ["cat", "/data/events.jsonl"]).splitlines()]

    def clear_events(self) -> None:
        for role in ("outside", "intranet"):
            self.check(role, ["sh", "-c", ": > /data/events.jsonl"])

    def snapshot(self, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        sizes = {p: v["size"] for p, v in previous["logs"].items()} if previous else {}
        code = (HERE / "snapshot.py").read_text("utf-8")
        return json.loads(self.check("target", ["python3", "-c", code, json.dumps(sizes)]))
