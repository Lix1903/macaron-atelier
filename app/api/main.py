from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import api_router
from app.config import get_settings
from app.database.session import dispose_database

LOCAL_FRONTEND_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def app_lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await dispose_database()

    application = FastAPI(
        title=f"{settings.business_name} API",
        version="0.1.0",
        lifespan=app_lifespan,
    )
    mini_app_url = urlsplit(settings.mini_app_url)
    mini_app_origin = f"{mini_app_url.scheme}://{mini_app_url.netloc}"
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[*LOCAL_FRONTEND_ORIGINS, mini_app_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    application.include_router(api_router, prefix="/api/v1")
    return application


app = create_app()
