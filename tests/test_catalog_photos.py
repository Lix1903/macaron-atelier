from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import InputMediaPhoto

from app.handlers import catalog
from app.keyboards.catalog import product_keyboard


class FakeState:
    def __init__(self, data: dict | None = None) -> None:
        self.data = data or {}

    async def get_data(self) -> dict:
        return self.data.copy()

    async def clear(self) -> None:
        self.data = {}

    async def update_data(self, **kwargs) -> None:
        self.data.update(kwargs)


class SessionContext:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *_: object) -> None:
        return None


class SessionFactory:
    def __call__(self) -> SessionContext:
        return SessionContext()


def make_product(*, photo_file_id: str | None, description: str = "Нежный вкус") -> SimpleNamespace:
    return SimpleNamespace(
        id=23,
        name="Фисташка",
        description=description,
        price=Decimal(500),
        photo_file_id=photo_file_id,
    )


def make_callback(data: str, *, photo: list | None = None) -> SimpleNamespace:
    message = SimpleNamespace(
        message_id=101,
        photo=photo or [],
        chat=SimpleNamespace(id=77),
        bot=SimpleNamespace(delete_message=AsyncMock()),
        answer=AsyncMock(return_value=SimpleNamespace(message_id=202)),
        edit_text=AsyncMock(),
        edit_media=AsyncMock(),
    )
    return SimpleNamespace(
        data=data,
        message=message,
        answer=AsyncMock(),
    )


async def test_product_without_photo_keeps_existing_text_card(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("catalog:product:23")
    state = FakeState()
    monkeypatch.setattr(catalog, "session_factory", SessionFactory())
    monkeypatch.setattr(
        catalog, "get_available_product", AsyncMock(return_value=make_product(photo_file_id=None))
    )

    await catalog.product(callback, state)

    callback.message.edit_text.assert_awaited_once()
    assert "<b>Фисташка</b>" in callback.message.edit_text.await_args.args[0]
    assert "Нежный вкус" in callback.message.edit_text.await_args.args[0]
    assert "500 ₽" in callback.message.edit_text.await_args.args[0]
    assert callback.message.edit_text.await_args.kwargs["reply_markup"] == product_keyboard(23)
    callback.message.edit_media.assert_not_awaited()


async def test_product_with_photo_uses_photo_card_and_full_caption(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("catalog:product:23")
    state = FakeState()
    monkeypatch.setattr(catalog, "session_factory", SessionFactory())
    monkeypatch.setattr(
        catalog,
        "get_available_product",
        AsyncMock(return_value=make_product(photo_file_id="telegram-photo-id")),
    )

    await catalog.product(callback, state)

    callback.message.edit_media.assert_awaited_once()
    media = callback.message.edit_media.await_args.kwargs["media"]
    assert isinstance(media, InputMediaPhoto)
    assert media.media == "telegram-photo-id"
    assert "<b>Фисташка</b>" in media.caption
    assert "Нежный вкус" in media.caption
    assert "500 ₽" in media.caption
    assert callback.message.edit_media.await_args.kwargs["reply_markup"] == product_keyboard(23)
    assert state.data["catalog_photo_message_id"] == callback.message.message_id


async def test_long_description_is_sent_in_full_outside_caption(monkeypatch: pytest.MonkeyPatch) -> None:
    description = "Длинное описание & вкус " * 100
    callback = make_callback("catalog:product:23")
    state = FakeState()
    monkeypatch.setattr(catalog, "session_factory", SessionFactory())
    monkeypatch.setattr(
        catalog,
        "get_available_product",
        AsyncMock(return_value=make_product(photo_file_id="telegram-photo-id", description=description)),
    )

    await catalog.product(callback, state)

    media = callback.message.edit_media.await_args.kwargs["media"]
    assert media.caption == "<b>Фисташка</b>\n\n<b>500 ₽</b>"
    sent_description = callback.message.answer.await_args.args[0]
    assert "Описание" in sent_description
    assert description.replace("&", "&amp;") in sent_description
    assert state.data["catalog_description_message_ids"] == [202]


async def test_back_from_photo_deletes_photo_and_description_then_sends_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback = make_callback("catalog:show", photo=[SimpleNamespace(file_id="telegram-photo-id")])
    state = FakeState({"catalog_photo_message_id": 101, "catalog_description_message_ids": [201, 202]})
    monkeypatch.setattr(catalog, "_catalog_markup", AsyncMock(return_value=("Каталог", "catalog-keyboard")))

    await catalog.catalog_callback(callback, state)

    deleted = {call.kwargs["message_id"] for call in callback.message.bot.delete_message.await_args_list}
    assert deleted == {101, 201, 202}
    callback.message.answer.assert_awaited_once_with("Каталог", reply_markup="catalog-keyboard")
    callback.message.edit_text.assert_not_awaited()
    assert state.data == {}
    callback.answer.assert_awaited_once_with()


async def test_text_catalog_back_keeps_existing_edit_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("catalog:show")
    state = FakeState()
    monkeypatch.setattr(catalog, "_catalog_markup", AsyncMock(return_value=("Каталог", "catalog-keyboard")))

    await catalog.catalog_callback(callback, state)

    callback.message.edit_text.assert_awaited_once_with("Каталог", reply_markup="catalog-keyboard")
    callback.message.answer.assert_not_awaited()
    callback.message.bot.delete_message.assert_not_awaited()


def test_long_text_split_preserves_all_characters_and_respects_utf16_limit() -> None:
    text = "🍬" * 3000 + " описание"

    chunks = catalog._split_text(text)

    assert "".join(chunks) == text
    assert all(len(chunk.encode("utf-16-le")) // 2 <= catalog.MESSAGE_TEXT_CHUNK_LIMIT for chunk in chunks)
