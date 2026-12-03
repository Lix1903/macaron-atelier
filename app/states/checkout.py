from aiogram.fsm.state import State, StatesGroup


class Checkout(StatesGroup):
    name = State()
    phone = State()
    delivery = State()
    comment = State()
    confirmation = State()
