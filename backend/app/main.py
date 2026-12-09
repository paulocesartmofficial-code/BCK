"""BCK Finance — API."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import get_settings
from .routers import auth, calendar, clients, contracts, dashboard, exports, imports, messaging, push, sync, system

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bck")


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(sync.hub.run())
    log.info("BCK Finance API %s iniciada", __version__)
    yield
    task.cancel()  # encerramento gracioso: para o laço de sincronização antes de sair


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="BCK Finance API",
        version=__version__,
        description="API do BCK Finance. Todas as rotas /api exigem token de administrador.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )
    origins = [o.strip() for o in s.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/") and "cache-control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        msgs = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query", "path"))
            msg = str(e.get("msg", "")).replace("Value error, ", "")
            msgs.append(f"{loc}: {msg}" if loc else msg)
        return JSONResponse(status_code=422, content={"detail": {"code": "validation", "message": "Dados inválidos — " + "; ".join(msgs), "fields": msgs}})

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content=jsonable_encoder({"detail": exc.detail}), headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        if isinstance(exc, HTTPException):
            raise exc
        log.exception("erro não tratado em %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": {"code": "internal", "message": "Erro interno. O problema foi registrado no log do servidor."}})

    for r in (system.router, auth.router, clients.router, clients.docs_router, contracts.router, dashboard.router, calendar.router, messaging.router, imports.router, exports.router, sync.router, push.router):
        app.include_router(r)
    return app


app = create_app()
