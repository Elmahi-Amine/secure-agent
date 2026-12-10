"""What the console client talks to: the daemon over HTTP, or a mock with canned answers."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from typing import Protocol

import httpx
from pydantic import ValidationError

from secure_agent.common.schemas import ChatRequest, ChatResponse, Step

DEFAULT_URL = "http://127.0.0.1:8765"
API_KEY_HEADER = "X-API-Key"  # same as the daemon's; client/ imports nothing from daemon/


class BackendError(Exception):
    """The only error the client catches from a backend (daemon down, bad API key, server error...)."""


class Backend(Protocol):
    name: str

    def send(self, request: ChatRequest) -> ChatResponse: ...


# --- Canned data -------------------------------------------------------------------------------
# Each scenario exercises one thing the UI must display well. Output looks like the Docker lab
# (supervisord, not systemd).

_DF = """\
Filesystem      Size  Used Avail Use% Mounted on
overlay          59G   41G   15G  74% /
tmpfs            64M     0   64M   0% /dev
shm              64M     0   64M   0% /dev/shm
/dev/sdd         59G   41G   15G  74% /etc/hosts"""

_NGINX_STATUS = "nginx                            RUNNING   pid 412, uptime 2 days, 3:01:12"

_NGINX_ERRORS = """\
2026/12/09 08:41:02 [error] 413#413: *1182 connect() failed (111: Connection refused) while connecting \
to upstream, client: 10.0.0.7, server: _, request: "GET /api/orders HTTP/1.1", upstream: \
"http://127.0.0.1:5000/api/orders"
2026/12/09 08:41:05 [error] 413#413: *1185 connect() failed (111: Connection refused) while connecting \
to upstream, client: 10.0.0.7, server: _, request: "GET /api/orders HTTP/1.1", upstream: \
"http://127.0.0.1:5000/api/orders"
2026/12/09 08:42:17 [error] 414#414: *1201 no live upstreams while connecting to upstream, \
client: 10.0.0.9, server: _, request: "POST /api/login HTTP/1.1", upstream: "http://app/api/login\""""

_ACCESS_TAIL = """\
10.0.0.7 - - [09/Dec/2026:09:14:01 +0000] "GET / HTTP/1.1" 200 612 "-" "curl/8.5.0"
10.0.0.9 - - [09/Dec/2026:09:14:03 +0000] "GET /api/health HTTP/1.1" 200 15 "-" "kube-probe/1.31\""""


def _app_log(lines: int = 200) -> str:
    paths = ("/api/orders", "/api/login", "/api/health", "/api/customers/42", "/static/app.js")
    out = []
    for i in range(lines):
        level = "WARN" if i % 37 == 0 else "INFO"
        status = 500 if i % 53 == 0 else 200
        out.append(
            f"2026-12-09T08:{i // 60:02d}:{i % 60:02d}Z {level} GET {paths[i % len(paths)]} "
            f"{status} {5 + i % 40}ms"
        )
    return "\n".join(out)


def _disk(_: int) -> ChatResponse:
    return ChatResponse(
        reply=(
            "The root filesystem is **74% full**: 41G used, **15G free** out of 59G. "
            "Nothing urgent, but worth a look if it keeps growing."
        ),
        steps=[Step(command="df -h", exit_code=0, stdout=_DF, duration_s=0.04)],
    )


def _nginx(_: int) -> ChatResponse:
    return ChatResponse(
        reply=(
            "nginx itself is **running**, but it can't reach the app behind it:\n\n"
            "- `connect() failed (111: Connection refused)` to `127.0.0.1:5000` since **08:41**\n"
            "- so `/api/*` requests fail with 502\n\n"
            "The Flask app looks down. Want me to check `supervisorctl status app` and its log?"
        ),
        steps=[
            Step(command="sudo supervisorctl status nginx", exit_code=0, stdout=_NGINX_STATUS,
                 duration_s=0.21),
            Step(command="sudo tail -n 20 /var/log/nginx/error.log", exit_code=0,
                 stdout=_NGINX_ERRORS, duration_s=0.03),
        ],
    )


def _restart(_: int) -> ChatResponse:
    return ChatResponse(
        reply=(
            "That failed: this server doesn't run systemd (services are managed by **supervisord**). "
            "The right command is `sudo supervisorctl restart nginx`."
        ),
        steps=[
            Step(
                command="sudo systemctl restart nginx",
                exit_code=1,
                stderr="System has not been booted with systemd as init system (PID 1). Can't operate.\n"
                "Failed to connect to bus: Host is down",
                duration_s=0.02,
            )
        ],
    )


def _follow(_: int) -> ChatResponse:
    return ChatResponse(
        reply=(
            "`tail -f` never ends on its own, so it was stopped after the 30 s limit. "
            "Here are the last lines it printed; use `tail -n 50` for a snapshot instead."
        ),
        steps=[
            Step(command="tail -f /var/log/nginx/access.log", exit_code=124, stdout=_ACCESS_TAIL,
                 duration_s=30.0, timed_out=True),
        ],
    )


def _big(_: int) -> ChatResponse:
    return ChatResponse(
        reply="200 requests in the last few minutes; **4 returned 500** and 6 warnings. Mostly healthy.",
        steps=[Step(command="tail -n 200 /var/log/app/app.log", exit_code=0, stdout=_app_log(),
                    duration_s=0.05)],
    )


def _offline(_: int) -> ChatResponse:
    raise BackendError("daemon unreachable at http://127.0.0.1:8765 (simulated by the mock)")


# Checked in order; the first trigger found in the message wins.
_SCENARIOS: list[tuple[tuple[str, ...], Callable[[int], ChatResponse]]] = [
    (("offline",), _offline),
    (("follow", "tail -f"), _follow),
    (("restart",), _restart),
    (("big", "app log"), _big),
    (("nginx",), _nginx),
    (("disk", "df", "space"), _disk),
]


class MockBackend:
    """Canned answers picked by keywords. `delay` (seconds) makes the spinner visible."""

    name = "mock"
    triggers = ("disk", "nginx", "restart", "follow", "big", "offline")

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.turns: Counter[str] = Counter()

    def send(self, request: ChatRequest) -> ChatResponse:
        self.turns[request.session_id] += 1
        turn = self.turns[request.session_id]
        if self.delay:
            time.sleep(self.delay)
        text = request.message.lower()
        for keywords, scenario in _SCENARIOS:
            if any(k in text for k in keywords):
                return scenario(turn)
        return ChatResponse(
            reply=(
                f"(mock) You said: *{request.message}*. This is turn **{turn}** of this session.\n\n"
                f"Try a message containing one of: {', '.join(f'`{t}`' for t in self.triggers)}."
            )
        )


# --- HTTP backend --------------------------------------------------------------------------------


class HttpBackend:
    """Talks to the daemon. Every failure becomes a BackendError with a message the user can act on."""

    def __init__(
        self,
        url: str = DEFAULT_URL,
        api_key: str = "",
        timeout: float = 300.0,
        transport: httpx.BaseTransport | None = None,  # tests pass an httpx.MockTransport
    ) -> None:
        self.url = url.rstrip("/")
        self.name = self.url.removeprefix("http://").removeprefix("https://")
        self.timeout = timeout
        # connect: fail fast when the daemon is down; read: an agent turn may run many commands.
        self._http = httpx.Client(
            base_url=self.url,
            headers={API_KEY_HEADER: api_key},
            timeout=httpx.Timeout(timeout, connect=5.0),
            transport=transport,
        )

    def health(self) -> None:
        """Raises BackendError if the daemon is not answering. Does not check the API key."""
        self._call("GET", "/health")

    def send(self, request: ChatRequest) -> ChatResponse:
        response = self._call("POST", "/chat", json=request.model_dump())
        try:
            return ChatResponse.model_validate_json(response.content)
        except ValidationError as e:
            raise BackendError(f"unexpected answer from the daemon ({e.error_count()} errors)") from e

    def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.ConnectError as e:
            raise BackendError(
                f"daemon unreachable at {self.url}. Is it running? Start it with `sa-daemon`."
            ) from e
        except httpx.TimeoutException as e:
            raise BackendError(f"no answer from the daemon within {self.timeout:.0f}s") from e
        except httpx.HTTPError as e:
            raise BackendError(f"connection to the daemon failed: {e}") from e

        if response.status_code == 401:
            raise BackendError(
                "the daemon refused the API key. Copy the key `sa-daemon` printed into SA_API_KEY."
            )
        if response.is_error:
            raise BackendError(f"daemon error {response.status_code}: {_detail(response)}")
        return response


def _detail(response: httpx.Response) -> str:
    """FastAPI puts the reason in {"detail": ...}; fall back to the raw body."""
    try:
        data = response.json()
    except ValueError:
        data = None
    detail = data.get("detail", response.text) if isinstance(data, dict) else response.text
    if isinstance(detail, list):  # 422 validation errors
        detail = "; ".join(str(d.get("msg", d)) for d in detail)
    return str(detail)[:300] or response.reason_phrase
