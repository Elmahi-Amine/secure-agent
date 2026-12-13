"""Where commands run: FakeEnv (canned outputs) and DockerEnv (`docker exec`). SSHEnv comes later."""

from secure_agent.daemon.environments.base import (
    DEFAULT_TIMEOUT_S,
    MAX_TIMEOUT_S,
    CommandResult,
    Environment,
    EnvironmentUnavailable,
    OutputClip,
)
from secure_agent.daemon.environments.docker_env import DockerEnv
from secure_agent.daemon.environments.fake import Canned, FakeEnv

__all__ = [
    "DEFAULT_TIMEOUT_S",
    "MAX_TIMEOUT_S",
    "Canned",
    "CommandResult",
    "DockerEnv",
    "Environment",
    "EnvironmentUnavailable",
    "FakeEnv",
    "OutputClip",
]
