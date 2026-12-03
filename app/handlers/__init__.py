from aiogram import Dispatcher

from app.handlers import admin, cart, catalog, checkout, common, orders, support


def register_handlers(dispatcher: Dispatcher) -> None:
    dispatcher.include_router(common.router)
    dispatcher.include_router(catalog.router)
    dispatcher.include_router(cart.router)
    dispatcher.include_router(support.router)
    dispatcher.include_router(checkout.router)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(orders.router)
