from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from .config import settings
from .database import Base, engine, ensure_sqlite_schema
from .rate_limit import RateLimitMiddleware, rate_limiter
from .routers import auth, devices, backups, launch, security, vault, file_history, restore_workflows
from .startup import (
    validate_production_configuration,
    validate_rate_limit_worker_configuration,
    validate_storage_startup,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_rate_limit_worker_configuration()
    Path(settings.storage_dir).mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    ensure_sqlite_schema()
    validate_production_configuration()
    validate_storage_startup()
    yield


app = FastAPI(
    title=settings.app_name,
    description="LifeVault MVP API for user-selected file backup, verification and recovery.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(RateLimitMiddleware, config=settings, limiter=rate_limiter)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(devices.router, prefix=settings.api_v1_prefix)
app.include_router(backups.router, prefix=settings.api_v1_prefix)
app.include_router(launch.router, prefix=settings.api_v1_prefix)
app.include_router(security.router, prefix=settings.api_v1_prefix)
app.include_router(vault.router, prefix=settings.api_v1_prefix)
app.include_router(file_history.router, prefix=settings.api_v1_prefix)
app.include_router(restore_workflows.router, prefix=settings.api_v1_prefix)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "service": "lifevault-api", "environment": settings.environment}


@app.get("/ready", tags=["Health"])
def ready():
    try:
        validate_storage_startup()
        if settings.database_url.startswith("sqlite"):
            database_status = "sqlite"
        else:
            from sqlalchemy import text
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            database_status = "connected"
        return {
            "status": "ready",
            "database": database_status,
            "storage_backend": settings.storage_backend,
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail={
            "status": "not_ready",
            "database": "unknown",
            "storage_backend": settings.storage_backend,
            "reason": str(exc),
        })
