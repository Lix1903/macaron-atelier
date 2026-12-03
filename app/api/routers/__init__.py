from fastapi import APIRouter

from app.api.routers.auth import router as auth_router
from app.api.routers.cart import router as cart_router
from app.api.routers.catalog import router as catalog_router
from app.api.routers.health import router as health_router
from app.api.routers.orders import router as orders_router
from app.api.routers.payments import router as payments_router
from app.api.routers.profile import router as profile_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(cart_router)
api_router.include_router(catalog_router)
api_router.include_router(health_router)
api_router.include_router(orders_router)
api_router.include_router(payments_router)
api_router.include_router(profile_router)
