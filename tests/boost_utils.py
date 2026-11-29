"""Helpers de tests para el nivel de boost (lo decide Payments; acá se fija directo en la base)."""

import asyncio
import uuid

from sqlalchemy import update

from app.models.server import Server
from tests import db_utils


def set_boost_level(server_id: str, level: int) -> None:
    """Deja el servidor en ese nivel de boost, como si hubiera llegado server.boost_level_changed."""

    async def _set():
        async with db_utils.TestingSessionLocal() as db:
            await db.execute(update(Server).where(Server.id == uuid.UUID(server_id)).values(boost_level=level))
            await db.commit()

    asyncio.run(_set())
