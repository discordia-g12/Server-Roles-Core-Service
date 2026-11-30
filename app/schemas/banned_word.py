import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BannedWordCreate(BaseModel):
    word: str = Field(..., min_length=1, max_length=100, pattern=r"^[^\x00]+$")

    @field_validator("word")
    @classmethod
    def clean_word(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("The word must not be blank")
        return value


class BannedWordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    server_id: uuid.UUID
    word: str
    created_by: str | None = None
    created_at: datetime
