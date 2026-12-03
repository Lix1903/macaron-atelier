from aiogram.fsm.state import State, StatesGroup


class AdminCatalog(StatesGroup):
    category_name = State()
    category_rename = State()
    product_name = State()
    product_description = State()
    product_price = State()
    product_name_edit = State()
    product_description_edit = State()
    product_price_edit = State()
    product_photo_edit = State()
