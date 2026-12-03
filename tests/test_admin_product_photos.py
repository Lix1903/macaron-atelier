from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.handlers import admin
from app.keyboards.admin import product_admin_keyboard
from app.services.product_images import ProductPhoto
from app.states.admin import AdminCatalog


class Transaction:
    def __init__(self, session: object) -> None:
        self.session = session

    async def __aenter__(self) -> object:
        return self.session

    async def __aexit__(self, *_: object) -> None:
        return None


class SessionFactory:
    def __init__(self) -> None:
        self.session = object()

    def __call__(self) -> Transaction:
        return Transaction(self.session)

    def begin(self) -> Transaction:
        return Transaction(self.session)


class FakeState:
    def __init__(self, data: dict | None = None) -> None:
        self.data = data or {}
        self.value = None

    async def clear(self) -> None:
        self.data = {}
        self.value = None

    async def update_data(self, **kwargs) -> None:
        self.data.update(kwargs)

    async def get_data(self) -> dict:
        return self.data.copy()

    async def set_state(self, value) -> None:
        self.value = value


def make_product(photo_file_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=23,
        category_id=4,
        name="Фисташка",
        description="Описание",
        price=Decimal(500),
        is_available=True,
        photo_file_id=photo_file_id,
    )


def make_callback(data: str, message: SimpleNamespace | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        data=data,
        message=message or SimpleNamespace(answer=AsyncMock(), edit_text=AsyncMock()),
        answer=AsyncMock(),
    )


def test_product_admin_keyboard_shows_add_or_replace_and_conditional_delete() -> None:
    without_photo = product_admin_keyboard(make_product())
    without_labels = [button.text for row in without_photo.inline_keyboard for button in row]
    without_callbacks = [button.callback_data for row in without_photo.inline_keyboard for button in row]
    assert "📷 Добавить фото" in without_labels
    assert "🗑 Удалить фото" not in without_labels
    assert "admin:product-photo:23" in without_callbacks

    with_photo = product_admin_keyboard(make_product("current-file-id"))
    with_labels = [button.text for row in with_photo.inline_keyboard for button in row]
    with_callbacks = [button.callback_data for row in with_photo.inline_keyboard for button in row]
    assert "📷 Заменить фото" in with_labels
    assert "🗑 Удалить фото" in with_labels
    assert "admin:product-photo-delete:23" in with_callbacks


async def test_photo_edit_start_stores_product_and_offers_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("admin:product-photo:23")
    state = FakeState()
    session_factory = SessionFactory()
    monkeypatch.setattr(admin, "session_factory", session_factory)
    monkeypatch.setattr(admin, "get_product_for_admin", AsyncMock(return_value=make_product()))

    await admin.edit_product_photo_start(callback, state)

    assert state.data == {"product_id": 23}
    assert state.value == AdminCatalog.product_photo_edit
    callback.message.answer.assert_awaited_once()
    assert "Отправьте фотографию" in callback.message.answer.await_args.args[0]
    assert callback.message.answer.await_args.kwargs["reply_markup"].inline_keyboard[0][0].text == "← Отмена"
    callback.answer.assert_awaited_once_with()


@pytest.mark.parametrize(
    ("existing_photo", "file_id"),
    [(None, "new-photo-id"), ("old-photo-id", "replacement-photo-id")],
    ids=["add-photo", "replace-photo"],
)
async def test_upload_saves_largest_photo_and_returns_to_product_card(
    monkeypatch: pytest.MonkeyPatch,
    existing_photo: str | None,
    file_id: str,
) -> None:
    product = make_product(file_id)
    state = FakeState({"product_id": 23})
    session_factory = SessionFactory()
    updated = AsyncMock(return_value=product)
    download = AsyncMock(return_value=ProductPhoto(b"\xff\xd8\xffcached", "image/jpeg"))
    monkeypatch.setattr(admin, "session_factory", session_factory)
    monkeypatch.setattr(admin, "update_product", updated)
    monkeypatch.setattr(admin, "download_product_photo", download)
    message = SimpleNamespace(
        photo=[
            SimpleNamespace(file_id="small-photo-id", width=100, height=100, file_size=1000),
            SimpleNamespace(file_id=file_id, width=1000, height=1000, file_size=10000),
            SimpleNamespace(file_id="medium-photo-id", width=500, height=500, file_size=5000),
        ],
        bot=object(),
        answer=AsyncMock(),
    )

    assert existing_photo in (None, "old-photo-id")
    await admin.save_product_photo(message, state)

    download.assert_awaited_once_with(message.bot, file_id)
    updated.assert_awaited_once_with(
        session_factory.session,
        23,
        photo_file_id=file_id,
        photo_data=b"\xff\xd8\xffcached",
        photo_content_type="image/jpeg",
    )
    assert state.value is None
    assert state.data == {}
    assert message.answer.await_count == 2
    assert "Фото товара сохранено." in message.answer.await_args_list[0].args
    card_answer = message.answer.await_args_list[1]
    assert "Фисташка" in card_answer.args[0]
    assert card_answer.kwargs["reply_markup"] == product_admin_keyboard(product)


async def test_photo_edit_cancel_returns_to_card_without_changing_product(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    product = make_product("unchanged-photo-id")
    callback = make_callback("admin:product-photo-cancel")
    state = FakeState({"product_id": 23})
    monkeypatch.setattr(admin, "session_factory", SessionFactory())
    monkeypatch.setattr(admin, "get_product_for_admin", AsyncMock(return_value=product))
    update = AsyncMock()
    monkeypatch.setattr(admin, "update_product", update)

    await admin.cancel_product_photo_edit(callback, state)

    assert state.data == {}
    callback.message.edit_text.assert_awaited_once_with(
        admin._product_text(product), reply_markup=product_admin_keyboard(product)
    )
    callback.answer.assert_awaited_once_with("Изменения отменены")
    update.assert_not_awaited()


async def test_delete_photo_sets_null_and_refreshes_product_card(monkeypatch: pytest.MonkeyPatch) -> None:
    product = make_product()
    callback = make_callback("admin:product-photo-delete:23")
    session_factory = SessionFactory()
    update = AsyncMock(return_value=product)
    monkeypatch.setattr(admin, "session_factory", session_factory)
    monkeypatch.setattr(admin, "update_product", update)

    await admin.delete_product_photo(callback)

    update.assert_awaited_once_with(
        session_factory.session,
        23,
        photo_file_id=None,
        photo_data=None,
        photo_content_type=None,
    )
    callback.message.edit_text.assert_awaited_once_with(
        admin._product_text(product), reply_markup=product_admin_keyboard(product)
    )
    callback.answer.assert_awaited_once_with("Фото удалено")
    assert all(
        button.text != "🗑 Удалить фото"
        for row in callback.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    )


async def test_non_photo_input_does_not_change_product(monkeypatch: pytest.MonkeyPatch) -> None:
    message = SimpleNamespace(answer=AsyncMock())
    monkeypatch.setattr(admin, "product_photo_upload_keyboard", lambda: "cancel-keyboard")
    update = AsyncMock()
    monkeypatch.setattr(admin, "update_product", update)

    await admin.require_product_photo(message)

    message.answer.assert_awaited_once_with(
        "Отправьте изображение как фотографию или нажмите «Отмена».", reply_markup="cancel-keyboard"
    )
    update.assert_not_awaited()


async def test_product_creation_still_finishes_after_price_without_photo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    product = make_product()
    session_factory = SessionFactory()
    create = AsyncMock(return_value=product)
    state = FakeState(
        {
            "category_id": 4,
            "product_name": "Фисташка",
            "product_description": "Описание",
        }
    )
    message = SimpleNamespace(text="500", answer=AsyncMock())
    monkeypatch.setattr(admin, "session_factory", session_factory)
    monkeypatch.setattr(admin, "create_product", create)

    await admin.new_product_price(message, state)

    create.assert_awaited_once_with(
        session_factory.session,
        category_id=4,
        slug=create.await_args.kwargs["slug"],
        name="Фисташка",
        description="Описание",
        price=Decimal(500),
    )
    assert state.data == {}
    assert state.value is None
    message.answer.assert_awaited_once_with("Позиция «Фисташка» добавлена за 500 ₽.")
