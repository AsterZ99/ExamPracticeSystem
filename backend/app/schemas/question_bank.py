from pydantic import BaseModel, Field
from datetime import datetime


class BankCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""


class BankUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class BankOut(BaseModel):
    id: int
    name: str
    description: str
    create_time: datetime

    model_config = {"from_attributes": True}
