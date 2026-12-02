import asyncio
import uuid

from fastapi import UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.emojis import clean_emoji_name, emoji_slots, normalize_emoji_name
from app.core.permissions import Permission
from app.exceptions import (
    ChannelNotFoundError,
    ConflictError,
    EmojiSlotsFullError,
    ForbiddenError,
    NotFoundError,
    ServerNotFoundError,
    ServerSuspendedError,
    UnprocessableEntityError,
)
from app.repositories.channel_access import ChannelAccessRepository
from app.repositories.server import ServerRepository
from app.repositories.server_emoji import ServerEmojiRepository
from app.services import storage
from app.services.image import normalize_emoji

# Dentro de server-icons/: es el único prefijo del bucket en el que el usuario IAM de Server-Roles puede escribir y
# que se lee sin firma desde las páginas de Discordia (infra/terraform/locals.tf, media_writers y
# media_public_prefixes). Un prefijo propio da AccessDenied al subir y 403 al mostrar.
EMOJIS_PREFIX = "server-icons/emojis"
MANAGE_EMOJIS_BITS = Permission.ADMINISTRATOR.value | Permission.MANAGE_SERVER.value
NAME_TAKEN = "There is already an emoji with that name in this server."


class ServerEmojiService:
    def __init__(self, repo: ServerEmojiRepository | None = None):
        self.repo = repo or ServerEmojiRepository()
        self.server_repo = ServerRepository()
        self.access_repo = ChannelAccessRepository()

    async def _get_server(self, db: AsyncSession, server_id: uuid.UUID):
        server = await self.server_repo.get_server_by_id(db, server_id)
        if not server:
            raise ServerNotFoundError()
        return server

    async def _require_manager(self, db: AsyncSession, server, user_id: str) -> None:
        if server.owner_id == user_id:
            return
        bitmasks = await self.server_repo.get_member_permission_bitmasks(db, server.id, user_id)
        if not any(mask & MANAGE_EMOJIS_BITS for mask in bitmasks):
            raise ForbiddenError("Missing required permission: MANAGE_SERVER")

    async def list_emojis(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> dict:
        server = await self._get_server(db, server_id)
        if not await self.server_repo.is_member(db, server_id, user_id):
            raise ForbiddenError("You are not a member of this server.")
        emojis = await self.repo.list_active(db, server_id)
        return {"emojis": emojis, "limit": emoji_slots(server.boost_level)}

    async def create_emoji(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, name: str, image: UploadFile):
        server = await self._get_server(db, server_id)
        await self._require_manager(db, server, user_id)

        clean = clean_emoji_name(name)
        if not clean:
            raise UnprocessableEntityError("The name must have 2 to 32 letters, numbers or underscores.")
        normalized = normalize_emoji_name(clean)

        # La imagen se valida antes de tocar el storage, un archivo invalido no persiste nada
        processed, animated = normalize_emoji(await image.read())

        slots = emoji_slots(server.boost_level)
        await self.repo.lock_server(db, server_id)
        if await self.repo.get_active_by_name(db, server_id, normalized):
            await db.rollback()
            raise ConflictError(NAME_TAKEN)
        if await self.repo.count_active(db, server_id) >= slots:
            await db.rollback()
            raise EmojiSlotsFullError(slots)

        url = await asyncio.to_thread(storage.upload_image, processed, f"{EMOJIS_PREFIX}/{server_id}")
        try:
            return await self.repo.add(db, server_id, clean, normalized, url, animated, created_by=user_id)
        except IntegrityError:
            await db.rollback()
            await asyncio.to_thread(storage.delete_image, url)
            raise ConflictError(NAME_TAKEN) from None
        except Exception:
            await db.rollback()
            await asyncio.to_thread(storage.delete_image, url)
            raise

    async def delete_emoji(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, emoji_id: uuid.UUID) -> None:
        server = await self._get_server(db, server_id)
        await self._require_manager(db, server, user_id)
        emoji = await self.repo.get_active_by_id(db, server_id, emoji_id)
        if not emoji:
            raise NotFoundError("Emoji not found.")
        # Solo se marca como eliminado, la imagen queda para que los mensajes viejos que lo usan sigan viendose
        await self.repo.soft_delete(db, emoji, deleted_by=user_id)

    async def get_channel_emoji(self, db: AsyncSession, channel_id: uuid.UUID, emoji_id: uuid.UUID):
        """Chat, al reaccionar con un emoji personalizado: el emoji tiene que ser de este servidor y estar activo.
        Uno eliminado o de otro servidor no existe para esto (404): ya no se puede usar en reacciones nuevas."""
        channel = await self.access_repo.get_channel(db, channel_id)
        if not channel:
            raise ChannelNotFoundError()
        if await self.access_repo.is_server_suspended(db, channel.server_id):
            raise ServerSuspendedError()
        emoji = await self.repo.get_active_by_id(db, channel.server_id, emoji_id)
        if not emoji:
            raise NotFoundError("Emoji not found.")
        return emoji
