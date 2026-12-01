import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ServerEmojiResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    server_id: uuid.UUID
    name: str
    image_url: str
    animated: bool
    created_by: str | None = None
    created_at: datetime


class ServerEmojiListResponse(BaseModel):
    emojis: list[ServerEmojiResponse]
    # Lugares totales según el nivel de boost del servidor (los usados son len(emojis))
    limit: int
