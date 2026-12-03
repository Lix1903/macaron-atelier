from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProfileResponse(BaseModel):
    first_name: str
    username: str | None
    phone: str | None


class ProfilePatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    phone: Annotated[str | None, Field(min_length=5, max_length=32)]

    @field_validator("phone", mode="before")
    @classmethod
    def normalize_empty_phone(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value
