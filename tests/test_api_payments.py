import json
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session
from app.api.main import app
from app.api.routers.payments import get_tbank_client
from app.api.session_store import create_api_session, revoke_api_session
from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models import Order, OrderStatus, Payment, PaymentStatus, User
from app.database.repositories.orders import set_order_status
from app.services.payments import cancel_active_order_payment
from app.services.tbank import TBankCancelResult, TBankClient, TBankRequestError


class SyncSessionAdapter:
    def __init__(self, session: Session) -> None:
        self.session = session

    async def get(self, model: type, identity: int) -> object | None:
        return self.session.get(model, identity)

    async def scalar(self, statement: object) -> object | None:
        return self.session.scalar(statement)

    async def scalars(self, statement: object) -> object:
        return self.session.scalars(statement)

    def add(self, entity: object) -> None:
        self.session.add(entity)

    async def flush(self) -> None:
        self.session.flush()

    async def commit(self) -> None:
        self.session.commit()


@pytest.fixture
def payment_db() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    session.add_all(
        [
            User(id=1, telegram_id=101, first_name="Ася"),
            User(id=2, telegram_id=202, first_name="Мира"),
        ]
    )
    session.flush()
    session.add(
        Order(
            id=1,
            user_id=1,
            status="new",
            customer_name="Ася",
            customer_phone="+7 900 000-00-01",
            delivery_address="Москва",
            total=Decimal("851.00"),
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def payment_api() -> tuple[
    Callable[..., Any],
    TBankClient,
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, dict[str, Any]],
]:
    calls: list[dict[str, Any]] = []
    state_calls: list[dict[str, Any]] = []
    payment_context: dict[str, dict[str, Any]] = {}
    state_overrides: dict[str, dict[str, Any]] = {}

    def handle_tbank(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if request.url.path.endswith("/v2/GetState"):
            assert request.headers.get("Authorization") == "Bearer test-api-token"
            state_calls.append(payload)
            context = payment_context[payload["PaymentId"]]
            result = {
                "Success": True,
                "ErrorCode": "0",
                "TerminalKey": "test-terminal",
                "PaymentId": payload["PaymentId"],
                "OrderId": context["OrderId"],
                "Amount": context["Amount"],
                "Status": "NEW",
            }
            result.update(state_overrides.get(payload["PaymentId"], {}))
            return httpx.Response(200, json=result)

        assert request.url.path.endswith("/v2/Init")
        assert request.url.host == "rest-api-test.tinkoff.ru"
        assert request.headers.get("Authorization") == "Bearer test-api-token"
        assert payload["TerminalKey"] == "test-terminal"
        assert payload["Token"] == TBankClient(settings).sign(payload)
        calls.append(payload)
        payment_id = f"tbank-{990 + len(calls)}"
        payment_context[payment_id] = payload
        return httpx.Response(
            200,
            json={
                "Success": True,
                "ErrorCode": "0",
                "PaymentId": payment_id,
                "PaymentURL": f"https://securepay.tinkoff.ru/confirm/{payment_id}",
            },
        )

    settings = get_settings().model_copy(
        update={
            "tbank_env": "test",
            "t_bank_terminal_key": "test-terminal",
            "t_bank_password": SecretStr("test-password"),
            "t_bank_api_token": SecretStr("test-api-token"),
            "t_bank_test_api_url": "https://rest-api-test.tinkoff.ru",
            "t_bank_webhook_url": "https://shop.example/api/v1/payments/tbank/webhook",
            "t_bank_success_url": "https://shop.example/mini-app",
        }
    )
    tbank = TBankClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(handle_tbank)))

    async def request(
        path: str,
        db: Session,
        *,
        user_id: int = 1,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        authenticated: bool = True,
        client_override: TBankClient | None = None,
    ) -> httpx.Response:
        adapter = SyncSessionAdapter(db)
        selected_client = client_override or tbank

        async def override_db_session() -> AsyncIterator[SyncSessionAdapter]:
            yield adapter

        async def override_tbank_client() -> TBankClient:
            return selected_client

        previous_db = app.dependency_overrides.get(get_db_session)
        previous_client = app.dependency_overrides.get(get_tbank_client)
        app.dependency_overrides[get_db_session] = override_db_session
        app.dependency_overrides[get_tbank_client] = override_tbank_client
        access_token: str | None = None
        headers: dict[str, str] = {}
        try:
            if authenticated:
                access_token, _ = create_api_session(user_id)
                headers["Authorization"] = f"Bearer {access_token}"
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.request(method, path, json=body, headers=headers)
                return response
        finally:
            if access_token is not None:
                revoke_api_session(access_token)
            if previous_db is None:
                app.dependency_overrides.pop(get_db_session, None)
            else:
                app.dependency_overrides[get_db_session] = previous_db
            if previous_client is None:
                app.dependency_overrides.pop(get_tbank_client, None)
            else:
                app.dependency_overrides[get_tbank_client] = previous_client

    return request, tbank, calls, state_calls, state_overrides


async def create_payment(request: Callable[..., Any], db: Session) -> httpx.Response:
    return await request("/api/v1/orders/1/payment", db, method="POST")


def signed_notification(tbank: TBankClient, **overrides: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "TerminalKey": "test-terminal",
        "OrderId": "ma-1-test-attempt",
        "PaymentId": "tbank-991",
        "Amount": 85100,
        "Status": "CONFIRMED",
        "Success": True,
        "ErrorCode": "0",
        **overrides,
    }
    fields["Token"] = tbank.sign(fields)
    return fields


async def cancel_pending_order(payment_db: Session, payment_api) -> tuple[Payment, TBankClient, Any]:
    request, tbank, init_calls, state_calls, _ = payment_api
    started = await create_payment(request, payment_db)
    assert started.status_code == 200
    payment = payment_db.scalar(select(Payment).order_by(Payment.id.desc()))
    assert payment is not None and payment.provider_payment_id is not None
    cancel_call = AsyncMock(return_value=TBankCancelResult(payment.provider_payment_id, "CANCELED"))
    tbank.cancel_payment = cancel_call
    adapter = SyncSessionAdapter(payment_db)
    await cancel_active_order_payment(adapter, order_id=1, client=tbank)
    await set_order_status(adapter, 1, OrderStatus.CANCELLED)
    return payment, tbank, (cancel_call, init_calls, state_calls)


def test_request_token_matches_tbank_official_example() -> None:
    settings = get_settings().model_copy(
        update={
            "t_bank_terminal_key": "MerchantTerminalKey",
            "t_bank_password": SecretStr("11111111111111"),
            "t_bank_api_token": SecretStr("test-api-token"),
        }
    )
    client = TBankClient(settings)

    token = client.sign(
        {
            "TerminalKey": "MerchantTerminalKey",
            "Amount": 19200,
            "OrderId": "00000",
            "Description": "Подарочная карта на 1000 рублей",
        }
    )

    assert token == "72dd466f8ace0a37a1f740ce5fb78101712bc0665d91a8108c7c8a0ccd426db2"


def test_tbank_environment_defaults_to_test(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TBANK_ENV", raising=False)
    settings = Settings(
        bot_token=SecretStr("test-token"),
        database_url="postgresql+asyncpg://user:password@localhost:5432/test",
        _env_file=None,
    )

    assert settings.tbank_env == "test"
    assert settings.t_bank_api_url == "https://rest-api-test.tinkoff.ru"


@pytest.mark.parametrize(
    "production_url",
    [
        "https://example.com",
        "https://securepay.tinkoff.ru.attacker.example",
        "https://securepay.tinkoff.ru:8443",
        "https://securepay.tinkoff.ru/v2",
        "https://user@securepay.tinkoff.ru",
        "http://securepay.tinkoff.ru",
    ],
)
def test_tbank_production_api_url_is_pinned_to_securepay(production_url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(
            bot_token=SecretStr("test-token"),
            database_url="postgresql+asyncpg://user:password@localhost:5432/test",
            t_bank_production_api_url=production_url,
            _env_file=None,
        )


@pytest.mark.parametrize("production_url", ["https://securepay.tinkoff.ru", "https://securepay.tinkoff.ru/"])
def test_tbank_production_api_url_accepts_pinned_host(production_url: str) -> None:
    settings = Settings(
        bot_token=SecretStr("test-token"),
        database_url="postgresql+asyncpg://user:password@localhost:5432/test",
        t_bank_production_api_url=production_url,
        _env_file=None,
    )

    assert settings.t_bank_production_api_url == production_url


@pytest.mark.asyncio
async def test_tbank_cancel_uses_signed_api_request_and_validates_response() -> None:
    requests: list[httpx.Request] = []
    settings = get_settings().model_copy(
        update={
            "tbank_env": "test",
            "t_bank_terminal_key": "test-terminal",
            "t_bank_password": SecretStr("test-password"),
            "t_bank_api_token": SecretStr("test-api-token"),
            "t_bank_test_api_url": "https://rest-api-test.tinkoff.ru",
        }
    )

    def handle_cancel(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = json.loads(request.content)
        assert request.url.path.endswith("/v2/Cancel")
        assert request.headers.get("Authorization") == "Bearer test-api-token"
        assert payload["Token"] == TBankClient(settings).sign(payload)
        assert payload["PaymentId"] == "tbank-991"
        return httpx.Response(
            200,
            json={
                "Success": True,
                "ErrorCode": "0",
                "TerminalKey": "test-terminal",
                "PaymentId": "tbank-991",
                "Status": "CANCELED",
            },
        )

    client = TBankClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(handle_cancel)))

    result = await client.cancel_payment("tbank-991")

    assert result == TBankCancelResult(payment_id="tbank-991", status="CANCELED")
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("environment", "expected_url"),
    [
        ("test", "https://rest-api-test.tinkoff.ru"),
        ("production", "https://securepay.tinkoff.ru"),
    ],
)
def test_tbank_environment_selects_its_configured_api_url(environment: str, expected_url: str) -> None:
    settings = get_settings().model_copy(update={"tbank_env": environment})

    assert TBankClient(settings).settings.t_bank_api_url == expected_url


@pytest.mark.asyncio
async def test_missing_credentials_leave_payment_disabled(payment_db: Session, payment_api) -> None:
    request, _, _, _, _ = payment_api
    unconfigured = TBankClient(
        get_settings().model_copy(
            update={"t_bank_terminal_key": None, "t_bank_password": None, "t_bank_api_token": None}
        )
    )

    response = await request(
        "/api/v1/orders/1/payment", payment_db, method="POST", client_override=unconfigured
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "payment_not_configured"
    assert payment_db.scalar(select(Payment)) is None


@pytest.mark.asyncio
async def test_payment_init_works_without_bearer_api_token(payment_db: Session, payment_api) -> None:
    request, tbank, _, _, _ = payment_api
    requests: list[httpx.Request] = []
    init_without_api_token = _mock_tbank_client(
        tbank.settings.model_copy(update={"t_bank_api_token": None}), requests
    )

    response = await request(
        "/api/v1/orders/1/payment",
        payment_db,
        method="POST",
        client_override=init_without_api_token,
    )

    assert response.status_code in {200, 201}
    assert len(requests) == 1
    assert "Authorization" not in requests[0].headers
    assert payment_db.scalar(select(Payment)) is not None


def _tbank_settings(api_token: str | None, **overrides: Any) -> Settings:
    update: dict[str, Any] = {
        "tbank_env": "test",
        "t_bank_terminal_key": "test-terminal",
        "t_bank_password": SecretStr("test-password"),
        "t_bank_api_token": SecretStr(api_token) if api_token else None,
        "t_bank_test_api_url": "https://rest-api-test.tinkoff.ru",
        "t_bank_success_url": "https://shop.example/mini-app",
    }
    update.update(overrides)
    return get_settings().model_copy(update=update)


def _mock_tbank_client(settings: Settings, requests: list[httpx.Request]) -> TBankClient:
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = json.loads(request.content)
        assert payload["Token"] == TBankClient(settings).sign(payload)
        base = {"Success": True, "ErrorCode": "0", "TerminalKey": "test-terminal"}
        if request.url.path.endswith("/v2/Init"):
            return httpx.Response(
                200,
                json={**base, "PaymentId": "991", "PaymentURL": "https://securepay.tinkoff.ru/confirm/991"},
            )
        if request.url.path.endswith("/v2/GetState"):
            return httpx.Response(
                200,
                json={**base, "PaymentId": "991", "OrderId": "order-1", "Amount": 100, "Status": "NEW"},
            )
        return httpx.Response(200, json={**base, "PaymentId": "991", "Status": "CANCELED"})

    return TBankClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(handle)))


@pytest.mark.asyncio
@pytest.mark.parametrize("api_token", [None, "test-api-token"])
async def test_tbank_methods_send_bearer_only_when_token_is_configured(api_token: str | None) -> None:
    requests: list[httpx.Request] = []
    client = _mock_tbank_client(_tbank_settings(api_token), requests)

    assert client.is_configured is True
    await client.init_payment(
        internal_order_id=1, provider_order_id="order-1", amount=100, description="Test"
    )
    await client.get_state("991")
    await client.cancel_payment("991")

    assert [request.url.path for request in requests] == ["/v2/Init", "/v2/GetState", "/v2/Cancel"]
    expected = f"Bearer {api_token}" if api_token else None
    for request in requests:
        assert request.headers.get("Authorization") == expected


@pytest.mark.parametrize("missing", ["t_bank_terminal_key", "t_bank_password"])
@pytest.mark.parametrize("api_token", [None, "test-api-token"])
def test_tbank_requires_terminal_key_and_password_regardless_of_bearer(
    missing: str, api_token: str | None
) -> None:
    client = TBankClient(_tbank_settings(api_token, **{missing: None}))

    assert client.is_configured is False
    assert client.has_signing_credentials is False


@pytest.mark.asyncio
async def test_tbank_read_timeout_persists_unresolved_attempt_and_blocks_new_init(
    payment_db: Session,
    payment_api,
    caplog: pytest.LogCaptureFixture,
) -> None:
    request, tbank, _, _, _ = payment_api

    def timeout_handler(provider_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("test-api-token must not be logged", request=provider_request)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler))
    client = TBankClient(tbank.settings, http_client)
    try:
        response = await request(
            "/api/v1/orders/1/payment",
            payment_db,
            method="POST",
            client_override=client,
        )
    finally:
        await http_client.aclose()
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "payment_provider_error"
    assert payment_db.get(Order, 1) is not None
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    assert payment.status == PaymentStatus.PENDING.value
    assert payment.provider_payment_id is None
    assert payment.payment_url is None
    assert payment_db.get(Order, 1).payment_status == PaymentStatus.PENDING.value
    assert "test-api-token" not in caplog.text
    assert "TerminalKey" not in caplog.text
    assert "Token" not in caplog.text
    payment_failure_records = [
        record for record in caplog.records if record.name == "app.api.routers.payments"
    ]
    assert len(payment_failure_records) == 1
    failure_record = payment_failure_records[0]
    assert failure_record.order_id == 1
    assert failure_record.operation == "init"
    assert failure_record.category == "timeout"
    assert failure_record.error_type == "ReadTimeout"
    assert failure_record.exc_info is None

    retry_response = await request("/api/v1/orders/1/payment", payment_db, method="POST")
    assert retry_response.status_code == 409
    assert retry_response.json()["detail"]["code"] == "payment_initialization_pending"


@pytest.mark.asyncio
async def test_tbank_init_connect_timeout_is_classified_without_logging_secrets(
    payment_api,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, tbank, _, _, _ = payment_api

    def timeout_handler(provider_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("test-api-token must not be logged", request=provider_request)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler))
    client = TBankClient(tbank.settings, http_client)
    try:
        with pytest.raises(TBankRequestError, match="timed out"):
            await client.init_payment(
                internal_order_id=1,
                provider_order_id="ma-1-timeout",
                amount=85100,
                description="Тестовый заказ",
            )
    finally:
        await http_client.aclose()

    assert any(getattr(record, "error_type", None) == "ConnectTimeout" for record in caplog.records)
    assert "test-api-token" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider_response",
    [
        pytest.param(httpx.Response(400, json={"message": "private response body"}), id="http-4xx"),
        pytest.param(httpx.Response(503, json={"message": "private response body"}), id="http-5xx"),
        pytest.param(httpx.Response(200, content=b"not-json"), id="invalid-json"),
        pytest.param(
            httpx.Response(200, json={"Success": False, "ErrorCode": "999"}), id="provider-rejected"
        ),
        pytest.param(httpx.Response(200, json={"Success": True, "PaymentId": "only-id"}), id="missing-url"),
        pytest.param(
            httpx.Response(200, json={"Success": True, "PaymentURL": "https://securepay.example"}),
            id="missing-id",
        ),
        pytest.param(httpx.Response(200, json=[]), id="unexpected-json-shape"),
    ],
)
async def test_tbank_init_rejects_http_and_malformed_responses_without_leaking_body(
    payment_api,
    provider_response: httpx.Response,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, tbank, _, _, _ = payment_api

    def response_handler(provider_request: httpx.Request) -> httpx.Response:
        assert provider_request.headers.get("Authorization") == "Bearer test-api-token"
        return provider_response

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(response_handler))
    client = TBankClient(tbank.settings, http_client)
    try:
        with pytest.raises(TBankRequestError):
            await client.init_payment(
                internal_order_id=1,
                provider_order_id="ma-1-invalid-response",
                amount=85100,
                description="Тестовый заказ",
            )
    finally:
        await http_client.aclose()

    assert "private response body" not in caplog.text
    assert "test-api-token" not in caplog.text


@pytest.mark.asyncio
async def test_payment_creation_is_owner_scoped_and_uses_saved_order_total(
    payment_db: Session, payment_api
) -> None:
    request, _, calls, _, _ = payment_api

    unauthenticated = await request(
        "/api/v1/orders/1/payment", payment_db, method="POST", authenticated=False
    )
    assert unauthenticated.status_code == 401

    foreign = await request("/api/v1/orders/1/payment", payment_db, user_id=2, method="POST")
    assert foreign.status_code == 404
    assert payment_db.scalar(select(Payment)) is None

    response = await request(
        "/api/v1/orders/1/payment",
        payment_db,
        method="POST",
        body={"amount": 1, "total": "0.01"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "payment_url": "https://securepay.tinkoff.ru/confirm/tbank-991",
        "payment_status": "pending",
    }
    payment = payment_db.scalar(select(Payment))
    assert payment is not None and payment.amount == 85100
    assert calls[0]["Amount"] == 85100
    assert calls[0]["OrderId"].startswith("ma-1-")
    assert parse_qs(urlsplit(calls[0]["SuccessURL"]).query) == {
        "payment_return": ["1"],
        "order_id": ["1"],
    }
    assert parse_qs(urlsplit(calls[0]["FailURL"]).query) == {
        "payment_return": ["1"],
        "order_id": ["1"],
    }
    assert "Password" not in calls[0]
    assert "test-api-token" not in repr(calls[0])


@pytest.mark.asyncio
async def test_payment_creation_is_idempotent_and_order_api_exposes_safe_payment_state(
    payment_db: Session, payment_api
) -> None:
    request, _, calls, state_calls, _ = payment_api
    first = await create_payment(request, payment_db)
    second = await create_payment(request, payment_db)
    detail = await request("/api/v1/orders/1", payment_db)

    assert first.status_code == second.status_code == detail.status_code == 200
    assert first.json()["payment_url"] == second.json()["payment_url"]
    assert len(calls) == 1
    assert len(state_calls) == 1
    assert detail.json()["payment_status"] == "pending"
    assert detail.json()["can_pay"] is True
    assert detail.json()["payment_url"] == first.json()["payment_url"]
    assert "provider_payment_id" not in detail.json()


@pytest.mark.asyncio
async def test_successful_webhook_sets_payment_state_without_changing_order_status(
    payment_db: Session, payment_api
) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    notification = signed_notification(tbank, OrderId=payment.provider_order_id)

    response = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=notification,
        authenticated=False,
    )

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert response.status_code == 200
    assert response.text == "OK"
    assert payment.status == "paid"
    assert order is not None and order.payment_status == "paid" and order.status == "new"


@pytest.mark.asyncio
async def test_repeated_successful_webhook_is_idempotent(payment_db: Session, payment_api) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    notification = signed_notification(tbank, OrderId=payment.provider_order_id)

    first = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=notification, authenticated=False
    )
    second = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=notification, authenticated=False
    )

    payment_db.refresh(payment)
    assert first.status_code == second.status_code == 200
    assert payment.status == "paid"
    assert len(list(payment_db.scalars(select(Payment)))) == 1


@pytest.mark.asyncio
async def test_invalid_webhook_signature_is_rejected(payment_db: Session, payment_api) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    notification = signed_notification(tbank, OrderId=payment.provider_order_id)
    notification["Token"] = "invalid"

    response = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=notification, authenticated=False
    )

    payment_db.refresh(payment)
    assert response.status_code == 401
    assert payment.status == "pending"


@pytest.mark.asyncio
async def test_webhook_rejects_unknown_payment_and_amount_mismatch(payment_db: Session, payment_api) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None

    unknown = signed_notification(tbank, PaymentId="unknown")
    unknown_response = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=unknown, authenticated=False
    )
    mismatch = signed_notification(tbank, OrderId=payment.provider_order_id, Amount=1)
    mismatch_response = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=mismatch, authenticated=False
    )

    payment_db.refresh(payment)
    assert unknown_response.status_code == 404
    assert mismatch_response.status_code == 400
    assert payment.status == "pending"


@pytest.mark.asyncio
async def test_paid_order_cannot_create_another_successful_payment(payment_db: Session, payment_api) -> None:
    request, tbank, calls, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=signed_notification(tbank, OrderId=payment.provider_order_id),
        authenticated=False,
    )

    response = await create_payment(request, payment_db)
    assert response.status_code == 200
    assert response.json() == {"payment_url": None, "payment_status": "paid"}
    assert len(calls) == 1
    assert len(list(payment_db.scalars(select(Payment)))) == 1


@pytest.mark.asyncio
async def test_unpaid_order_stays_unpaid_without_webhook(payment_db: Session, payment_api) -> None:
    request, _, _, _, _ = payment_api
    await create_payment(request, payment_db)
    response = await request("/api/v1/orders/1", payment_db)

    assert response.status_code == 200
    assert response.json()["status"] == "new"
    assert response.json()["payment_status"] == "pending"
    assert response.json()["can_pay"] is True


@pytest.mark.asyncio
async def test_auth_fail_marks_attempt_failed_and_retry_creates_a_new_payment(
    payment_db: Session, payment_api
) -> None:
    request, tbank, init_calls, _, _ = payment_api
    first_response = await create_payment(request, payment_db)
    first_payment = payment_db.scalar(select(Payment).order_by(Payment.id))
    assert first_payment is not None

    failed = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=signed_notification(
            tbank,
            PaymentId=first_payment.provider_payment_id,
            OrderId=first_payment.provider_order_id,
            Status="AUTH_FAIL",
            Success=False,
        ),
        authenticated=False,
    )
    payment_db.refresh(first_payment)
    assert failed.status_code == 200
    assert first_payment.status == "failed"
    order = payment_db.get(Order, 1)
    assert order is not None and order.payment_status == "failed"

    second_response = await create_payment(request, payment_db)
    attempts = list(payment_db.scalars(select(Payment).order_by(Payment.id)))
    assert second_response.status_code == 200
    assert second_response.json()["payment_status"] == "pending"
    assert first_response.json()["payment_url"] != second_response.json()["payment_url"]
    assert len(attempts) == 2
    assert attempts[1].provider_order_id != attempts[0].provider_order_id
    assert init_calls[0]["OrderId"] != init_calls[1]["OrderId"]

    stale_notification = signed_notification(
        tbank,
        PaymentId=first_payment.provider_payment_id,
        OrderId=first_payment.provider_order_id,
        Status="REJECTED",
        Success=False,
    )
    stale_response = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=stale_notification,
        authenticated=False,
    )
    payment_db.refresh(first_payment)
    payment_db.refresh(attempts[1])
    order = payment_db.get(Order, 1)
    assert stale_response.status_code == 200
    assert first_payment.status == "failed"
    assert attempts[1].status == "pending"
    assert order is not None and order.payment_status == "pending"


@pytest.mark.asyncio
async def test_payment_start_does_not_reuse_pending_url_when_get_state_is_terminal(
    payment_db: Session, payment_api
) -> None:
    request, _, init_calls, state_calls, state_overrides = payment_api
    first_response = await create_payment(request, payment_db)
    first_payment = payment_db.scalar(select(Payment))
    assert first_payment is not None and first_payment.provider_payment_id is not None
    state_overrides[first_payment.provider_payment_id] = {"Status": "AUTH_FAIL"}

    second_response = await create_payment(request, payment_db)
    attempts = list(payment_db.scalars(select(Payment).order_by(Payment.id)))
    order = payment_db.get(Order, 1)

    assert second_response.status_code == 200
    assert second_response.json()["payment_status"] == "pending"
    assert first_response.json()["payment_url"] != second_response.json()["payment_url"]
    assert len(init_calls) == len(attempts) == 2
    assert len(state_calls) == 1
    assert attempts[0].status == "failed"
    assert attempts[0].provider_order_id != attempts[1].provider_order_id
    assert order is not None and order.payment_status == "pending"


@pytest.mark.asyncio
@pytest.mark.parametrize("late_status", ["REJECTED", "AUTH_FAIL"])
async def test_paid_payment_is_not_reverted_by_late_negative_webhook(
    payment_db: Session, payment_api, late_status: str
) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    confirmed = signed_notification(
        tbank,
        PaymentId=payment.provider_payment_id,
        OrderId=payment.provider_order_id,
        Status="CONFIRMED",
        Success=True,
    )
    success = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=confirmed, authenticated=False
    )
    late = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=signed_notification(
            tbank,
            PaymentId=payment.provider_payment_id,
            OrderId=payment.provider_order_id,
            Status=late_status,
            Success=False,
        ),
        authenticated=False,
    )

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert success.status_code == late.status_code == 200
    assert payment.status == "paid"
    assert order is not None and order.payment_status == "paid"


@pytest.mark.asyncio
async def test_repeated_rejected_webhook_is_idempotent(payment_db: Session, payment_api) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None
    rejected = signed_notification(
        tbank,
        PaymentId=payment.provider_payment_id,
        OrderId=payment.provider_order_id,
        Status="REJECTED",
        Success=False,
    )

    first = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=rejected, authenticated=False
    )
    second = await request(
        "/api/v1/payments/tbank/webhook", payment_db, method="POST", body=rejected, authenticated=False
    )

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert first.status_code == second.status_code == 200
    assert payment.status == "failed"
    assert order is not None and order.payment_status == "failed"


@pytest.mark.asyncio
async def test_payment_status_endpoint_uses_get_state_and_is_owner_scoped(
    payment_db: Session, payment_api
) -> None:
    request, _, _, state_calls, state_overrides = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None and payment.provider_payment_id is not None
    state_overrides[payment.provider_payment_id] = {"Status": "CONFIRMED"}

    unauthenticated = await request("/api/v1/orders/1/payment/status", payment_db, authenticated=False)
    foreign = await request("/api/v1/orders/1/payment/status", payment_db, user_id=2)
    response = await request("/api/v1/orders/1/payment/status", payment_db)

    assert unauthenticated.status_code == 401
    assert foreign.status_code == 404
    assert response.status_code == 200
    assert response.json() == {"order_id": 1, "payment_status": "paid"}
    assert len(state_calls) == 1
    assert state_calls[0]["PaymentId"] == payment.provider_payment_id
    assert state_calls[0]["Token"] == payment_api[1].sign(
        {"TerminalKey": "test-terminal", "PaymentId": payment.provider_payment_id}
    )
    assert "Authorization" not in response.headers

    no_second_lookup = await request("/api/v1/orders/1/payment/status", payment_db)
    assert no_second_lookup.status_code == 200
    assert len(state_calls) == 1


@pytest.mark.asyncio
async def test_get_state_mismatch_does_not_update_payment(payment_db: Session, payment_api) -> None:
    request, _, _, _, state_overrides = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None and payment.provider_payment_id is not None
    state_overrides[payment.provider_payment_id] = {"Status": "CONFIRMED", "Amount": 1}

    response = await request("/api/v1/orders/1/payment/status", payment_db)

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert response.status_code == 502
    assert payment.status == "pending"
    assert order is not None and order.payment_status == "pending"


@pytest.mark.asyncio
async def test_cancel_pending_payment_blocks_retries_and_hides_saved_payment_url(
    payment_db: Session, payment_api
) -> None:
    request, _, init_calls, _, _ = payment_api
    payment, _, calls = await cancel_pending_order(payment_db, payment_api)
    cancel_call, _, state_calls = calls

    detail = await request("/api/v1/orders/1", payment_db)
    status = await request("/api/v1/orders/1/payment/status", payment_db)
    retries = [await create_payment(request, payment_db) for _ in range(3)]

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert detail.status_code == status.status_code == 200
    assert detail.json()["status"] == "cancelled"
    assert detail.json()["can_pay"] is False
    assert detail.json()["payment_status"] == "canceled"
    assert detail.json()["payment_url"] is None
    assert status.json() == {"order_id": 1, "payment_status": "canceled"}
    assert all(response.status_code == 409 for response in retries)
    assert all(response.json()["detail"]["code"] == "payment_not_available" for response in retries)
    assert payment.status == PaymentStatus.CANCELED.value
    assert payment.payment_url is None
    assert order is not None and order.payment_status == PaymentStatus.CANCELED.value
    cancel_call.assert_awaited_once_with(payment.provider_payment_id)
    assert len(list(payment_db.scalars(select(Payment)))) == 1
    assert len(init_calls) == 1
    assert len(state_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("late_status", "success"),
    [
        ("CONFIRMED", True),
        ("AUTHORIZED", True),
        ("REJECTED", False),
        ("DEADLINE_EXPIRED", False),
        ("CANCELED", False),
    ],
)
async def test_late_webhook_cannot_change_cancelled_order_or_reactivate_attempt(
    payment_db: Session,
    payment_api,
    late_status: str,
    success: bool,
) -> None:
    request, _, _, _, _ = payment_api
    payment, tbank, _ = await cancel_pending_order(payment_db, payment_api)
    notification = signed_notification(
        tbank,
        PaymentId=payment.provider_payment_id,
        OrderId=payment.provider_order_id,
        Status=late_status,
        Success=success,
    )

    response = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=notification,
        authenticated=False,
    )

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert response.status_code == 200
    assert payment.status == PaymentStatus.CANCELED.value
    assert payment.payment_url is None
    assert order is not None
    assert order.status == OrderStatus.CANCELLED.value
    assert order.payment_status == PaymentStatus.CANCELED.value


@pytest.mark.asyncio
async def test_cancelling_paid_order_preserves_paid_attempt_without_refund(
    payment_db: Session, payment_api
) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None and payment.provider_payment_id is not None
    confirmation = signed_notification(
        tbank,
        PaymentId=payment.provider_payment_id,
        OrderId=payment.provider_order_id,
        Status="CONFIRMED",
        Success=True,
    )
    confirmed = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=confirmation,
        authenticated=False,
    )
    cancel_call = AsyncMock()
    tbank.cancel_payment = cancel_call
    adapter = SyncSessionAdapter(payment_db)
    await cancel_active_order_payment(adapter, order_id=1, client=tbank)
    await set_order_status(adapter, 1, OrderStatus.CANCELLED)

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert confirmed.status_code == 200
    assert payment.status == PaymentStatus.PAID.value
    assert order is not None
    assert order.status == OrderStatus.CANCELLED.value
    assert order.payment_status == PaymentStatus.PAID.value
    cancel_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancel_does_not_call_provider_cancel_when_get_state_finds_payment_confirmed(
    payment_db: Session, payment_api
) -> None:
    request, tbank, _, _, state_overrides = payment_api
    await create_payment(request, payment_db)
    payment = payment_db.scalar(select(Payment))
    assert payment is not None and payment.provider_payment_id is not None
    state_overrides[payment.provider_payment_id] = {"Status": "CONFIRMED"}
    cancel_call = AsyncMock()
    tbank.cancel_payment = cancel_call
    adapter = SyncSessionAdapter(payment_db)

    await cancel_active_order_payment(adapter, order_id=1, client=tbank)
    await set_order_status(adapter, 1, OrderStatus.CANCELLED)

    payment_db.refresh(payment)
    order = payment_db.get(Order, 1)
    assert payment.status == PaymentStatus.PAID.value
    assert order is not None
    assert order.status == OrderStatus.CANCELLED.value
    assert order.payment_status == PaymentStatus.PAID.value
    cancel_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_old_attempt_webhook_after_cancellation_cannot_change_order(
    payment_db: Session, payment_api
) -> None:
    request, tbank, _, _, _ = payment_api
    await create_payment(request, payment_db)
    old_attempt = payment_db.scalar(select(Payment).order_by(Payment.id))
    assert old_attempt is not None and old_attempt.provider_payment_id is not None
    rejected = signed_notification(
        tbank,
        PaymentId=old_attempt.provider_payment_id,
        OrderId=old_attempt.provider_order_id,
        Status="REJECTED",
        Success=False,
    )
    rejected_response = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=rejected,
        authenticated=False,
    )
    assert rejected_response.status_code == 200
    await create_payment(request, payment_db)
    current_attempt = payment_db.scalar(select(Payment).order_by(Payment.id.desc()))
    assert current_attempt is not None
    cancel_call = AsyncMock(return_value=TBankCancelResult(current_attempt.provider_payment_id, "CANCELED"))
    tbank.cancel_payment = cancel_call
    adapter = SyncSessionAdapter(payment_db)
    await cancel_active_order_payment(adapter, order_id=1, client=tbank)
    await set_order_status(adapter, 1, OrderStatus.CANCELLED)

    stale_confirmed = signed_notification(
        tbank,
        PaymentId=old_attempt.provider_payment_id,
        OrderId=old_attempt.provider_order_id,
        Status="CONFIRMED",
        Success=True,
    )
    response = await request(
        "/api/v1/payments/tbank/webhook",
        payment_db,
        method="POST",
        body=stale_confirmed,
        authenticated=False,
    )

    payment_db.refresh(old_attempt)
    payment_db.refresh(current_attempt)
    order = payment_db.get(Order, 1)
    assert response.status_code == 200
    assert old_attempt.status == PaymentStatus.FAILED.value
    assert current_attempt.status == PaymentStatus.CANCELED.value
    assert order is not None
    assert order.status == OrderStatus.CANCELLED.value
    assert order.payment_status == PaymentStatus.CANCELED.value
