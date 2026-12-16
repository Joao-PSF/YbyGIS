"""Who may change data. YbyGIS has no login; this keeps a future public demo from accepting writes.

- YBY_MODE=local (default): writes only from this machine (loopback). A LAN or internet client can read.
- YBY_MODE=publico: read-only for everyone; writes need the X-YbyGIS-Token header equal to YBY_WRITE_TOKEN
  (for the owner's scripts; the token never goes to the browser app).
Requests larger than YBY_MAX_BODY_MB are refused before they are read.
"""

import hmac
import re
from ipaddress import ip_address

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import settings

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def is_loopback(host: str | None) -> bool:
    try:
        return host is not None and ip_address(host).is_loopback
    except ValueError:
        return host == "testclient"  # Starlette's TestClient


def has_token(request: Request) -> bool:
    token = settings.write_token
    sent = request.headers.get("x-ybygis-token", "")
    return bool(token) and hmac.compare_digest(sent.encode(), token.encode())


# publico: POSTs that only compute (nothing saved, so visitors never see each other's work).
# /system/quixada is idempotent once the study exists (seed it before opening the site).
COMPUTE_ONLY = re.compile(
    r"^/api/(system/quixada|system/[\w-]+/simulate|analysis/scenario|analysis/priorities|cbers/ndvi"
    r"|flood/[\w-]+/exposure|ops/leak-priority|ops/expansion|imports/[\w-]+/validate)$"
)


def can_write(request: Request) -> bool:
    if has_token(request):
        return True
    if settings.mode == "publico":
        return request.method == "POST" and bool(COMPUTE_ONLY.match(request.url.path))
    # behind a reverse proxy every client looks local: public deployments must use YBY_MODE=publico
    return is_loopback(request.client.host if request.client else None)


class Guard:
    """Pure ASGI middleware (does not buffer bodies)."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > settings.max_body_mb * 2**20:
            return await JSONResponse({"detail": f"Envio maior que {settings.max_body_mb} MB."}, 413)(scope, receive, send)
        # /api/v1 checks access by project, for reading as well (app/runs.py)
        if request.method in WRITE_METHODS and request.url.path.startswith("/api/") and not request.url.path.startswith("/api/v1/") and not can_write(request):
            msg = (
                "Demonstração pública somente leitura: alterações não são aceitas pelo servidor."
                if settings.mode == "publico"
                else "Alterações só são aceitas a partir deste computador (modo local)."
            )
            return await JSONResponse({"detail": msg}, 403)(scope, receive, send)
        await self.app(scope, receive, send)
