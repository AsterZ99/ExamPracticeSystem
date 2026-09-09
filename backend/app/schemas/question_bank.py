from pydantic import BaseModel, Field
from datetime import datetime
from typing import Any


class BankCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    source_config: dict[str, Any] | None = None


class BankUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    source_config: dict[str, Any] | None = None


class BankSettingsUpdate(BaseModel):
    bank_order: list[int] = Field(default_factory=list)
    default_bank_id: int | None = None


class BankOut(BaseModel):
    id: int
    name: str
    description: str
    source_config: dict[str, Any] | None
    sort_order: int
    is_default: bool
    create_time: datetime

    model_config = {"from_attributes": True}
