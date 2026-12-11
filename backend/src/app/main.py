from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

import app.models  # noqa: F401
from app.config import settings
from app.database import async_session_factory, uses_postgres
from app.local_chat import LocalChat, router as local_chat_router
from modules.administration.interfaces.router import router as administration_router
from modules.app_state.interfaces.router import router as app_state_router
from modules.ats_line.interfaces.router import router as ats_line_router
from modules.asset_management.interfaces.router import router as asset_router
from modules.identity_access.interfaces.router import router as identity_router
from modules.maintenance_execution.interfaces.router import router as maintenance_router
from modules.maintenance_execution.interfaces.notifications_router import router as notifications_router
from modules.maintenance_execution.interfaces.solutions_router import router as solutions_router
from modules.maintenance_execution.interfaces.planning_router import router as planning_router
from modules.maintenance_execution.interfaces.tool_admin_router import router as tool_admin_router
from modules.workforce_scheduling.interfaces.router import router as schedule_router


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, version="0.1.0")
    app.state.local_chat = LocalChat(settings)

    origins = [
        origin.strip()
        for origin in settings.backend_cors_origins.split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "environment": settings.environment}

    @app.get("/health/db", tags=["system"])
    async def database_health() -> dict[str, str]:
        if not uses_postgres():
            return {"status": "skipped", "repository_backend": settings.repository_backend}

        async with async_session_factory() as session:
            await session.execute(text("select 1"))
        return {"status": "ok", "repository_backend": settings.repository_backend}

    app.include_router(identity_router, prefix=settings.api_v1_prefix)
    app.include_router(local_chat_router, prefix=settings.api_v1_prefix)
    app.include_router(administration_router, prefix=settings.api_v1_prefix)
    app.include_router(app_state_router, prefix=settings.api_v1_prefix)
    app.include_router(ats_line_router, prefix=settings.api_v1_prefix)
    app.include_router(asset_router, prefix=settings.api_v1_prefix)
    app.include_router(maintenance_router, prefix=settings.api_v1_prefix)
    app.include_router(notifications_router, prefix=settings.api_v1_prefix)
    app.include_router(solutions_router, prefix=settings.api_v1_prefix)
    app.include_router(planning_router, prefix=settings.api_v1_prefix)
    app.include_router(tool_admin_router, prefix=settings.api_v1_prefix)
    app.include_router(schedule_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
