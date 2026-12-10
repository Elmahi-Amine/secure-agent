"""HTTP API. The contract (POST /chat, GET /health) is fixed: later stages change the agent, not this."""

import logging
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from secure_agent import __version__
from secure_agent.common.schemas import ChatRequest, ChatResponse
from secure_agent.daemon.agent import AgentError, ChatAgent
from secure_agent.daemon.auth import ApiKeyCheck

log = logging.getLogger("secure_agent.daemon")

API_KEY_HEADER = "X-API-Key"


def create_app(agent: ChatAgent, key_check: ApiKeyCheck) -> FastAPI:
    app = FastAPI(title="Secure Agent daemon", version=__version__)
    header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)

    def require_key(key: Annotated[str | None, Depends(header)]) -> None:
        if not key_check.verify(key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing or wrong API key",
                headers={"WWW-Authenticate": API_KEY_HEADER},
            )

    @app.exception_handler(AgentError)
    async def agent_error(_: Request, exc: AgentError) -> JSONResponse:
        log.warning("agent error: %s", exc)
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        # Starlette still logs the traceback; the client only learns that something broke.
        return JSONResponse(status_code=500, content={"detail": "internal error (see daemon log)"})

    @app.get("/health")
    def health() -> dict[str, str]:
        """Public on purpose (for systemd/monitoring): says nothing but "up"."""
        return {"status": "ok", "version": __version__}

    @app.post("/chat", dependencies=[Depends(require_key)])
    def chat(request: ChatRequest) -> ChatResponse:
        # Sync on purpose: FastAPI runs it in a thread pool, so blocking env calls don't stall the server.
        return agent.reply(request.session_id, request.message)

    return app
