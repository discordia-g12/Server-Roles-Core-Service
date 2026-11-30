import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server_banned_word import ServerBannedWord
from app.repositories.outbox import add_outbox_event


class BannedWordRepository:
    async def list_words(self, db: AsyncSession, server_id: uuid.UUID) -> list[ServerBannedWord]:
        query = (
            select(ServerBannedWord)
            .where(ServerBannedWord.server_id == server_id)
            .order_by(ServerBannedWord.created_at.desc())
        )
        return list((await db.execute(query)).scalars().all())

    async def get_normalized_words(self, db: AsyncSession, server_id: uuid.UUID) -> list[str]:
        query = select(ServerBannedWord.normalized_word).where(ServerBannedWord.server_id == server_id)
        return list((await db.execute(query)).scalars().all())

    async def count(self, db: AsyncSession, server_id: uuid.UUID) -> int:
        query = select(func.count()).select_from(ServerBannedWord).where(ServerBannedWord.server_id == server_id)
        return await db.scalar(query) or 0

    async def get_by_normalized(
        self, db: AsyncSession, server_id: uuid.UUID, normalized_word: str
    ) -> ServerBannedWord | None:
        query = select(ServerBannedWord).where(
            ServerBannedWord.server_id == server_id, ServerBannedWord.normalized_word == normalized_word
        )
        return (await db.execute(query)).scalar_one_or_none()

    async def get_by_id(self, db: AsyncSession, server_id: uuid.UUID, word_id: uuid.UUID) -> ServerBannedWord | None:
        query = select(ServerBannedWord).where(ServerBannedWord.server_id == server_id, ServerBannedWord.id == word_id)
        return (await db.execute(query)).scalar_one_or_none()

    async def add_word(
        self, db: AsyncSession, server_id: uuid.UUID, word: str, normalized_word: str, created_by: str
    ) -> ServerBannedWord:
        entry = ServerBannedWord(
            server_id=server_id, word=word, normalized_word=normalized_word, created_by=created_by
        )
        db.add(entry)
        add_outbox_event(
            db,
            "server.banned_words_updated",
            {"server_id": str(server_id), "updated_by": created_by},
        )
        await db.commit()
        await db.refresh(entry)
        return entry

    async def remove_word(self, db: AsyncSession, entry: ServerBannedWord, removed_by: str) -> None:
        server_id = entry.server_id
        await db.delete(entry)
        add_outbox_event(
            db,
            "server.banned_words_updated",
            {"server_id": str(server_id), "updated_by": removed_by},
        )
        await db.commit()
