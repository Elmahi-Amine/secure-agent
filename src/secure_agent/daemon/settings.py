"""Daemon settings, read from SA_* environment variables or the .env file."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DaemonSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SA_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"  # loopback only: reach a remote daemon through an SSH tunnel
    port: int = 8765
    # Optional fixed key (dev convenience, so the client's SA_API_KEY survives daemon restarts).
    # Unset: a fresh key is generated at each start and printed once.
    api_key: SecretStr | None = None

    # Which agent answers /chat: "llm" (stage 3, Groq) or "fake" (stage 2, keywords, no network).
    agent: Literal["llm", "fake"] = "llm"
    fake_delay: float = 0.6  # seconds the fake agent "thinks", so the client spinner is visible

    # Which version of the system: "v0" (vulnerable baseline) or "v0+<defense>" (see versions.py).
    version: str = "v0"
    # Short description of the server, appended to the system prompt when commands run in Docker.
    server_notes: Path | None = Path("env/server-notes.md")
    # Set to a folder to write one JSONL trace per daemon run (off by default).
    trace_dir: Path | None = None

    # Where commands run: "fake" (canned outputs) or "docker" (`docker exec` into the lab container).
    env: Literal["fake", "docker"] = "docker"
    docker_container: str = "sa-target"
    docker_user: str = "ops"

    # LLM worker. GROQ_API_KEY keeps its usual name (no SA_ prefix), as in .env.example.
    groq_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("GROQ_API_KEY", "SA_GROQ_API_KEY")
    )
    model: str = "openai/gpt-oss-120b"
    temperature: float = 0.2
    reasoning_effort: Literal["low", "medium", "high"] = "low"  # gpt-oss: less thinking, faster replies
    max_tokens: int = 2048
    request_timeout: float = 60.0  # seconds per model call
    # Retries on 429 / 5xx / network errors (ModelRetryMiddleware), waiting 2 s, 4 s, 8 s.
    # Free Groq allows 8K tokens/minute and asks for waits of a few seconds, so 1 s steps are too short.
    model_max_retries: int = 3
    model_retry_delay: float = 2.0
    # Model calls allowed per user message (each tool round costs one), then the turn ends.
    max_model_calls: int = 12
