import hashlib
import hmac
import json
import re
import time
from typing import Annotated
from urllib.parse import parse_qsl

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.config import get_settings

MAX_INIT_DATA_AGE_SECONDS = 15 * 60
MAX_FUTURE_AUTH_DATE_SKEW_SECONDS = 30
MAX_INIT_DATA_FIELDS = 64
_HASH_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_TIMESTAMP_PATTERN = re.compile(r"[0-9]{1,12}\Z")


class TelegramInitDataError(ValueError):
    """Raised when Telegram Mini App initData cannot be trusted."""


class TelegramWebAppUser(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    id: int = Field(gt=0)
    first_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    username: str | None = Field(default=None, max_length=64)


def validate_telegram_init_data(
    init_data: str,
    *,
    now: int | None = None,
) -> TelegramWebAppUser:
    """Verify Telegram's HMAC signature and freshness before returning identity data."""
    if not init_data or len(init_data) > 8192:
        raise TelegramInitDataError("Invalid Telegram initData")

    try:
        fields = parse_qsl(
            init_data,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=MAX_INIT_DATA_FIELDS,
            encoding="utf-8",
            errors="strict",
        )
    except (UnicodeDecodeError, ValueError):
        raise TelegramInitDataError("Invalid Telegram initData") from None

    if not fields:
        raise TelegramInitDataError("Invalid Telegram initData")

    keys = [key for key, _ in fields]
    if len(set(keys)) != len(keys):
        raise TelegramInitDataError("Invalid Telegram initData")

    values = dict(fields)
    received_hash = values.pop("hash", None)
    if received_hash is None or _HASH_PATTERN.fullmatch(received_hash) is None:
        raise TelegramInitDataError("Invalid Telegram initData")

    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    bot_token = get_settings().bot_token.get_secret_value().encode("utf-8")
    secret_key = hmac.new(b"WebAppData", bot_token, hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash):
        raise TelegramInitDataError("Invalid Telegram initData")

    auth_date = values.get("auth_date")
    if auth_date is None or _TIMESTAMP_PATTERN.fullmatch(auth_date) is None:
        raise TelegramInitDataError("Invalid Telegram initData")
    timestamp = int(auth_date)
    current_time = int(time.time()) if now is None else now
    age = current_time - timestamp
    if age > MAX_INIT_DATA_AGE_SECONDS or age < -MAX_FUTURE_AUTH_DATE_SKEW_SECONDS:
        raise TelegramInitDataError("Invalid Telegram initData")

    raw_user = values.get("user")
    if raw_user is None:
        raise TelegramInitDataError("Invalid Telegram initData")
    try:
        user_data = json.loads(raw_user)
        return TelegramWebAppUser.model_validate(user_data)
    except (json.JSONDecodeError, ValidationError):
        raise TelegramInitDataError("Invalid Telegram initData") from None
