from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import admin, ai_assistant, auth, deadlines, health, notifications, profile, scholarships
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal
from app.services.seed import seed_admin_from_env, seed_initial_sources


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.APP_DEBUG)
    # Seed official source registry (no fabricated scholarships)
    try:
        db = SessionLocal()
        try:
            seed_initial_sources(db)
            seed_admin_from_env(db)
        finally:
            db.close()
    except Exception:
        # DB may not yet be migrated on cold start during tests
        pass
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    settings.validate_security_settings()
    app = FastAPI(
        title="ScholarAlert API",
        description="Proactive Scholarship Opportunity Intelligence System — REST API",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        path = request.url.path
        if path.startswith("/docs") or path.startswith("/redoc") or path == "/openapi.json":
            # Allow FastAPI interactive API documentation assets without loosening API CSP
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
                "frame-ancestors 'none'; base-uri 'none'",
            )
        else:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )

        forwarded_proto = request.headers.get("x-forwarded-proto", "").lower()
        is_https = request.url.scheme == "https" or forwarded_proto == "https"
        if settings.is_production and is_https:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    prefix = "/api/v1"
    app.include_router(health.router, prefix=prefix)
    app.include_router(auth.router, prefix=prefix)
    app.include_router(profile.router, prefix=prefix)
    app.include_router(scholarships.router, prefix=prefix)
    app.include_router(deadlines.router, prefix=prefix)
    app.include_router(notifications.router, prefix=prefix)
    app.include_router(ai_assistant.router, prefix=prefix)
    app.include_router(admin.router, prefix=prefix)
    return app


app = create_app()
