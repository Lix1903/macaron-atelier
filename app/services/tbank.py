from __future__ import annotations

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class TBankConfigurationError(RuntimeError):
    """Raised when payment credentials have not been configured."""


class TBankRequestError(RuntimeError):
    """Raised when the acquiring API cannot initialize a payment."""


@dataclass(frozen=True)
class TBankInitResult:
    payment_id: str
    payment_url: str


@dataclass(frozen=True)
class TBankCancelResult:
    payment_id: str
    status: str


@dataclass(frozen=True)
class TBankPaymentState:
    terminal_key: str
    payment_id: str
    order_id: str
    amount: int
    status: str
    success: bool


class TBankClient:
    """HTTP client for the T-Bank Internet Acquiring endpoints used by checkout."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self.http_client = http_client

    @property
    def has_signing_credentials(self) -> bool:
        password = self.settings.t_bank_password
        return bool(self.settings.t_bank_terminal_key and password and password.get_secret_value().strip())

    @property
    def is_configured(self) -> bool:
        return bool(
            self.has_signing_credentials
            and self.settings.t_bank_success_url
            and self.settings.t_bank_success_url.strip()
        )

    @property
    def has_api_credentials(self) -> bool:
        # The Bearer API token is optional; requests are authenticated by the signed Token field.
        return self.has_signing_credentials

    def require_configured(self) -> None:
        if not self.is_configured:
            raise TBankConfigurationError("T-Bank acquiring credentials are not configured")

    def require_api_credentials(self) -> None:
        if not self.has_api_credentials:
            raise TBankConfigurationError("T-Bank acquiring credentials are not configured")

    def sign(self, fields: dict[str, object]) -> str:
        if not self.has_signing_credentials:
            raise TBankConfigurationError("T-Bank signing credentials are not configured")
        secret = self.settings.t_bank_password
        assert secret is not None
        signed_fields = {
            key: value
            for key, value in fields.items()
            if key not in {"Token", "Password", "Data", "Receipt"} and value is not None
        }
        signed_fields["Password"] = secret.get_secret_value()
        value_string = "".join(_string_value(signed_fields[key]) for key in sorted(signed_fields))
        return hashlib.sha256(value_string.encode("utf-8")).hexdigest()

    def verify_notification(self, fields: dict[str, object]) -> bool:
        if not self.has_signing_credentials:
            return False
        terminal_key = fields.get("TerminalKey")
        token = fields.get("Token")
        if terminal_key != self.settings.t_bank_terminal_key or not isinstance(token, str):
            return False
        return hmac.compare_digest(token.lower(), self.sign(fields))

    async def init_payment(
        self,
        *,
        internal_order_id: int,
        provider_order_id: str,
        amount: int,
        description: str,
    ) -> TBankInitResult:
        self.require_configured()
        assert self.settings.t_bank_terminal_key is not None
        payload: dict[str, object] = {
            "TerminalKey": self.settings.t_bank_terminal_key,
            "Amount": amount,
            "OrderId": provider_order_id,
            "Description": description[:140],
        }
        if self.settings.t_bank_webhook_url:
            payload["NotificationURL"] = self.settings.t_bank_webhook_url
        assert self.settings.t_bank_success_url is not None
        payload["SuccessURL"] = _with_order_return(self.settings.t_bank_success_url, internal_order_id)
        fail_url = self.settings.t_bank_fail_url or self.settings.t_bank_success_url
        payload["FailURL"] = _with_order_return(fail_url, internal_order_id)
        payload["Token"] = self.sign(payload)

        url = f"{self.settings.t_bank_api_url.rstrip('/')}/v2/Init"
        try:
            if self.http_client is None:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.post(url, json=payload, headers=self._headers())
            else:
                response = await self.http_client.post(url, json=payload, headers=self._headers())
            response.raise_for_status()
            result = response.json()
        except httpx.TimeoutException as error:
            logger.warning(
                "T-Bank Init timed out",
                extra={"error_type": type(error).__name__},
            )
            raise TBankRequestError("T-Bank Init request timed out") from error
        except httpx.HTTPStatusError as error:
            logger.warning(
                "T-Bank Init returned an HTTP error",
                extra={"http_status": error.response.status_code},
            )
            raise TBankRequestError("T-Bank Init returned an HTTP error") from error
        except httpx.HTTPError as error:
            logger.warning(
                "T-Bank Init transport failed",
                extra={"error_type": type(error).__name__},
            )
            raise TBankRequestError("T-Bank Init request failed") from error
        except ValueError as error:
            logger.warning(
                "T-Bank Init returned invalid JSON",
                extra={"error_type": type(error).__name__},
            )
            raise TBankRequestError("T-Bank Init returned invalid JSON") from error

        if not isinstance(result, dict) or result.get("Success") is not True:
            error_code = result.get("ErrorCode") if isinstance(result, dict) else None
            safe_error_code = str(error_code) if isinstance(error_code, (str, int)) else ""
            logger.warning(
                "T-Bank rejected Init request",
                extra={
                    "provider_error_code": safe_error_code
                    if re.fullmatch(r"[A-Za-z0-9_-]{1,24}", safe_error_code)
                    else "unknown"
                },
            )
            raise TBankRequestError("T-Bank rejected Init request")

        payment_id = result.get("PaymentId")
        payment_url = result.get("PaymentURL")
        if payment_id is None or not isinstance(payment_url, str) or not payment_url.startswith("https://"):
            logger.warning("T-Bank Init response is missing payment identity or a secure payment URL")
            raise TBankRequestError("T-Bank Init response is missing a valid payment URL")
        return TBankInitResult(payment_id=str(payment_id), payment_url=payment_url)

    async def get_state(self, payment_id: str) -> TBankPaymentState:
        self.require_api_credentials()
        assert self.settings.t_bank_terminal_key is not None
        payload: dict[str, object] = {
            "TerminalKey": self.settings.t_bank_terminal_key,
            "PaymentId": payment_id,
        }
        payload["Token"] = self.sign(payload)
        url = f"{self.settings.t_bank_api_url.rstrip('/')}/v2/GetState"
        try:
            if self.http_client is None:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.post(url, json=payload, headers=self._headers())
            else:
                response = await self.http_client.post(url, json=payload, headers=self._headers())
            response.raise_for_status()
            result = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise TBankRequestError("T-Bank GetState request failed") from error

        if not isinstance(result, dict) or result.get("Success") is not True:
            error_code = result.get("ErrorCode") if isinstance(result, dict) else None
            raise TBankRequestError(f"T-Bank GetState failed (code={error_code or 'unknown'})")

        terminal_key = result.get("TerminalKey")
        result_payment_id = result.get("PaymentId")
        order_id = result.get("OrderId")
        status = result.get("Status")
        amount = result.get("Amount")
        if (
            not isinstance(terminal_key, str)
            or not isinstance(result_payment_id, (str, int))
            or not isinstance(order_id, str)
            or not isinstance(status, str)
            or isinstance(amount, bool)
            or not isinstance(amount, int)
        ):
            raise TBankRequestError("T-Bank GetState response is missing payment identity, amount, or status")

        return TBankPaymentState(
            terminal_key=terminal_key,
            payment_id=str(result_payment_id),
            order_id=order_id,
            amount=amount,
            status=status,
            success=True,
        )

    async def cancel_payment(self, payment_id: str) -> TBankCancelResult:
        """Cancel an unpaid T-Bank attempt without issuing a refund for a confirmed payment."""
        self.require_api_credentials()
        assert self.settings.t_bank_terminal_key is not None
        payload: dict[str, object] = {
            "TerminalKey": self.settings.t_bank_terminal_key,
            "PaymentId": payment_id,
        }
        payload["Token"] = self.sign(payload)
        url = f"{self.settings.t_bank_api_url.rstrip('/')}/v2/Cancel"
        try:
            if self.http_client is None:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.post(url, json=payload, headers=self._headers())
            else:
                response = await self.http_client.post(url, json=payload, headers=self._headers())
            response.raise_for_status()
            result = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise TBankRequestError("T-Bank Cancel request failed") from error

        if not isinstance(result, dict) or result.get("Success") is not True:
            error_code = result.get("ErrorCode") if isinstance(result, dict) else None
            raise TBankRequestError(f"T-Bank Cancel failed (code={error_code or 'unknown'})")
        result_terminal_key = result.get("TerminalKey")
        result_payment_id = result.get("PaymentId")
        status = result.get("Status")
        if (
            result_terminal_key != self.settings.t_bank_terminal_key
            or result_payment_id is None
            or str(result_payment_id) != payment_id
            or not isinstance(status, str)
        ):
            raise TBankRequestError("T-Bank Cancel response does not match the saved payment")
        return TBankCancelResult(payment_id=payment_id, status=status)

    def _headers(self) -> dict[str, str]:
        token = self.settings.t_bank_api_token
        if token is None or not token.get_secret_value().strip():
            return {}
        return {"Authorization": f"Bearer {token.get_secret_value()}"}


def _string_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _with_order_return(url: str, order_id: int) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({"payment_return": "1", "order_id": str(order_id)})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
