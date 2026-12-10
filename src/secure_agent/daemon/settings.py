"""Daemon settings, read from SA_* environment variables or the .env file."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DaemonSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SA_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"  # loopback only: reach a remote daemon through an SSH tunnel
    port: int = 8765
    # Optional fixed key (dev convenience, so the client's SA_API_KEY survives daemon restarts).
    # Unset: a fresh key is generated at each start and printed once.
    api_key: SecretStr | None = None
    fake_delay: float = 0.6  # seconds the fake agent "thinks", so the client spinner is visible
