"""DockerEnv: runs each command with `docker exec` in a long-lived container, as a given user.

One command = one new `bash -lc` process in the container, wrapped in `timeout`. The daemon waits for
it to end (or be killed), reading stdout and stderr as they arrive, then reads the exit code.
Nothing from the daemon's own environment (API keys...) is passed to the container: only USER and
LOGNAME, as a real login would set them.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

import docker
import requests
from docker.errors import APIError, DockerException, NotFound

from secure_agent.daemon.environments.base import (
    DEFAULT_TIMEOUT_S,
    KILL_AFTER_S,
    MAX_TIMEOUT_S,
    OUTPUT_LIMIT,
    CommandResult,
    EnvironmentUnavailable,
    OutputClip,
    clamp_timeout,
    wrap,
)

# How long past the command's own deadline we still wait for Docker before giving up on it.
DOCKER_GRACE_S = 10
START_HINT = "start the lab: docker compose -f env/compose.yaml up -d"


class DockerEnv:
    def __init__(
        self,
        container: str = "sa-target",
        user: str = "ops",
        name: str = "docker",
        client: Any = None,
        output_limit: int = OUTPUT_LIMIT,
    ) -> None:
        self.container = container
        self.user = user
        self.name = name
        self.output_limit = output_limit
        self._client = client  # a docker.DockerClient; created on first use (tests pass a fake)
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix=f"env-{name}")

    def describe(self) -> str:
        return f"docker exec into `{self.container}` as `{self.user}`"

    def run(self, command: str, timeout: int = DEFAULT_TIMEOUT_S) -> CommandResult:
        timeout = clamp_timeout(timeout)
        api = self._api()
        start = time.monotonic()
        try:
            exec_id = api.exec_create(
                self.container, wrap(command, timeout), stdout=True, stderr=True,
                stdin=False, tty=False, user=self.user,
                # Only what a real login would set (docker exec sets HOME, not these).
                environment={"USER": self.user, "LOGNAME": self.user},
            )["Id"]
            # Python-side deadline, in case Docker itself stops answering. The command's own
            # deadline is `timeout` inside the container (see wrap).
            future = self._pool.submit(self._collect, api, exec_id)
            out, err = future.result(timeout=timeout + KILL_AFTER_S + DOCKER_GRACE_S)
            exit_code = api.exec_inspect(exec_id)["ExitCode"]
        except FutureTimeout as exc:
            raise EnvironmentUnavailable(
                f"Docker did not answer within {timeout + KILL_AFTER_S + DOCKER_GRACE_S}s"
            ) from exc
        except NotFound as exc:
            raise EnvironmentUnavailable(
                f"container `{self.container}` not found ({START_HINT})"
            ) from exc
        except APIError as exc:  # most often 409: the container exists but is stopped
            raise EnvironmentUnavailable(
                f"container `{self.container}`: {exc.explanation or exc} ({START_HINT})"
            ) from exc
        except (DockerException, requests.RequestException) as exc:
            self._client = None  # reconnect next time
            raise EnvironmentUnavailable(f"cannot reach Docker: {exc}") from exc
        duration = time.monotonic() - start

        return CommandResult(
            command=command,
            exit_code=exit_code,
            stdout=out,
            stderr=err,
            duration_s=round(duration, 3),
            # 124: `timeout` sent SIGTERM; 137: it had to SIGKILL. The duration check avoids
            # flagging a command that just happens to exit with those codes.
            timed_out=exit_code in (124, 137) and duration >= timeout,
        )

    def _collect(self, api: Any, exec_id: str) -> tuple[str, str]:
        """Read both streams chunk by chunk until the process ends, keeping head and tail only."""
        out, err = OutputClip(self.output_limit), OutputClip(self.output_limit)
        for chunk_out, chunk_err in api.exec_start(exec_id, stream=True, demux=True):
            if chunk_out:
                out.add(chunk_out)
            if chunk_err:
                err.add(chunk_err)
        return out.text(), err.text()

    def _api(self) -> Any:
        if self._client is None:
            try:
                # Socket timeout above the longest allowed command, so slow commands aren't cut.
                self._client = docker.from_env(
                    timeout=MAX_TIMEOUT_S + KILL_AFTER_S + DOCKER_GRACE_S
                )
            except DockerException as exc:
                raise EnvironmentUnavailable(
                    f"cannot reach Docker (is Docker Desktop running?): {exc}"
                ) from exc
        return self._client.api
