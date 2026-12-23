from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.api.errors import install_error_handlers
from app.api.main import api_router
from app.core.config import Settings
from app.integrations.security import Argon2PasswordHasher
from app.repositories.postgres.connection import Connection


async def configure_connection(connection: Connection) -> None:
    await connection.execute("SET TIME ZONE 'UTC'")
    await connection.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = AsyncConnectionPool(
            config.conninfo,
            kwargs={"row_factory": dict_row},
            configure=configure_connection,
            min_size=1,
            max_size=10,
            timeout=5,
            open=False,
        )
        async with pool:
            await pool.wait(timeout=10)
            app.state.pool = pool
            app.state.hasher = Argon2PasswordHasher()
            yield

    app = FastAPI(
        title="Система управления конференциями",
        version="1.0.0",
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
    )
    app.state.settings = config
    install_error_handlers(app)
    if config.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
    app.include_router(api_router)

    @app.get("/health/live", tags=["health"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready(request: Request) -> dict[str, str]:
        async with request.app.state.pool.connection() as connection:
            await connection.execute("SELECT 1")
        return {"status": "ok"}

    return app


app = create_app()
