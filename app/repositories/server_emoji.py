import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server import Server
from app.models.server_emoji import ServerEmoji
from app.models.server_member import ServerMember
from app.repositories.outbox import add_outbox_event


class ServerEmojiRepository:
    async def list_active(self, db: AsyncSession, server_id: uuid.UUID) -> list[ServerEmoji]:
        query = (
            select(ServerEmoji)
            .where(ServerEmoji.server_id == server_id, ServerEmoji.deleted_at.is_(None))
            .order_by(ServerEmoji.created_at.desc())
        )
        return list((await db.execute(query)).scalars().all())

    async def count_active(self, db: AsyncSession, server_id: uuid.UUID) -> int:
        query = (
            select(func.count())
            .select_from(ServerEmoji)
            .where(ServerEmoji.server_id == server_id, ServerEmoji.deleted_at.is_(None))
        )
        return await db.scalar(query) or 0

    async def get_active_by_name(
        self, db: AsyncSession, server_id: uuid.UUID, normalized_name: str
    ) -> ServerEmoji | None:
        query = select(ServerEmoji).where(
            ServerEmoji.server_id == server_id,
            ServerEmoji.normalized_name == normalized_name,
            ServerEmoji.deleted_at.is_(None),
        )
        return (await db.execute(query)).scalar_one_or_none()

    async def get_active_by_id(
        self, db: AsyncSession, server_id: uuid.UUID, emoji_id: uuid.UUID
    ) -> ServerEmoji | None:
        query = select(ServerEmoji).where(
            ServerEmoji.server_id == server_id, ServerEmoji.id == emoji_id, ServerEmoji.deleted_at.is_(None)
        )
        return (await db.execute(query)).scalar_one_or_none()

    async def get_active_in_member_servers(
        self, db: AsyncSession, user_id: str, emoji_id: uuid.UUID
    ) -> ServerEmoji | None:
        """El emoji activo, si es de un servidor (no suspendido) del que el usuario es miembro."""
        query = (
            select(ServerEmoji)
            .join(ServerMember, ServerMember.server_id == ServerEmoji.server_id)
            .join(Server, Server.id == ServerEmoji.server_id)
            .where(
                ServerEmoji.id == emoji_id,
                ServerEmoji.deleted_at.is_(None),
                ServerMember.user_id == user_id,
                Server.suspended_at.is_(None),
            )
        )
        return (await db.execute(query)).scalar_one_or_none()

    async def lock_server(self, db: AsyncSession, server_id: uuid.UUID) -> None:
        # Dos altas a la vez en el último lugar libre se hacen de a una, la segunda ve el cupo lleno.
        await db.execute(select(Server.id).where(Server.id == server_id).with_for_update())

    async def add(
        self,
        db: AsyncSession,
        server_id: uuid.UUID,
        name: str,
        normalized_name: str,
        image_url: str,
        animated: bool,
        created_by: str,
    ) -> ServerEmoji:
        emoji = ServerEmoji(
            server_id=server_id,
            name=name,
            normalized_name=normalized_name,
            image_url=image_url,
            animated=animated,
            created_by=created_by,
        )
        db.add(emoji)
        add_outbox_event(db, "server.emojis_updated", {"server_id": str(server_id), "updated_by": created_by})
        await db.commit()
        await db.refresh(emoji)
        return emoji

    async def soft_delete(self, db: AsyncSession, emoji: ServerEmoji, deleted_by: str) -> None:
        emoji.deleted_at = datetime.now(UTC).replace(tzinfo=None)
        add_outbox_event(db, "server.emojis_updated", {"server_id": str(emoji.server_id), "updated_by": deleted_by})
        await db.commit()
