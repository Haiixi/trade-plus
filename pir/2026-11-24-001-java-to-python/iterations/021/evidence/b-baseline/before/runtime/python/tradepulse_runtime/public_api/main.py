"""Public 8080 FastAPI entry point replacing the Spring Boot bootstrap module."""

from __future__ import annotations

from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from tradepulse_runtime.public_api.config import (
    ConfigError,
    Settings,
    verify_worker_database_target,
)
from tradepulse_runtime.public_api.errors import install_exception_handlers
from tradepulse_runtime.public_api.middleware import JwtAuthMiddleware
from tradepulse_runtime.public_api.router_auth import router as auth_router
from tradepulse_runtime.public_api.router_backtest import router as backtest_router
from tradepulse_runtime.public_api.router_custom_indicator import (
    router as custom_indicator_router,
)
from tradepulse_runtime.public_api.router_health import router as health_router
from tradepulse_runtime.public_api.router_ingest import router as ingest_router
from tradepulse_runtime.public_api.router_marketdata import router as marketdata_router
from tradepulse_runtime.public_api.router_strategy import router as strategy_router
from tradepulse_runtime.public_api.router_watchlist import router as watchlist_router
from tradepulse_runtime.public_api.store import (
    REQUIRED_SCHEMA_VERSION,
    SqlStoreFactory,
    StoreFactory,
)


def _schema_ready(factory: StoreFactory) -> bool:
    with factory.open() as store:
        store.ping()
        return store.schema_ready()


def create_app(
    settings: Settings | None = None,
    store_factory: StoreFactory | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    factory = store_factory or SqlStoreFactory(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings_now = app.state.settings
        if settings_now.database_url and settings_now.worker_dsn:
            try:
                await anyio.to_thread.run_sync(
                    verify_worker_database_target,
                    settings_now.database_url,
                    settings_now.worker_dsn,
                )
            except ConfigError as ex:
                raise RuntimeError(str(ex)) from ex
        if app.state.settings.startup_schema_check:
            ready = await anyio.to_thread.run_sync(_schema_ready, app.state.store_factory)
            if not ready:
                raise RuntimeError(
                    "database schema is not migrated to V"
                    f"{REQUIRED_SCHEMA_VERSION}; run db-migrate before starting the public API"
                )
        yield

    app = FastAPI(title="TradePulse Public API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.store_factory = factory

    install_exception_handlers(app)
    app.include_router(auth_router)
    app.include_router(backtest_router)
    app.include_router(custom_indicator_router)
    app.include_router(marketdata_router)
    app.include_router(strategy_router)
    app.include_router(watchlist_router)
    app.include_router(ingest_router)
    app.include_router(health_router)

    app.add_middleware(JwtAuthMiddleware, settings=settings, store_factory=factory)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_allowed_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        allow_credentials=True,
    )
    return app


app = create_app()