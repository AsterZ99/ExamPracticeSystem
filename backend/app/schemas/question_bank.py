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


class BankOut(BaseModel):
    id: int
    name: str
    description: str
    source_config: dict[str, Any] | None
    create_time: datetime

    model_config = {"from_attributes": True}
