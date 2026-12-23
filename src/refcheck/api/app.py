from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from refcheck.api.demo import router as demo_router
from refcheck.api.routes import router
from refcheck.config import get_settings
from refcheck.observability import setup_logging

DOCS_PATHS = ("/docs", "/redoc")  # FastAPI's docs pages load scripts from a CDN
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)


def create_app() -> FastAPI:
    setup_logging(get_settings())
    app = FastAPI(title="RefCheck", version="0.1.0")
    app.include_router(router)
    app.include_router(demo_router)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.update(HEADERS)
        if not request.url.path.startswith(DOCS_PATHS):
            response.headers["Content-Security-Policy"] = CSP
        return response

    return app


app = create_app()
