import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.banned_words import find_banned_words, normalize
from app.core.emojis import extract_emoji_ids
from app.core.permissions import Permission
from app.exceptions import (
    BadRequestError,
    ChannelNotFoundError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServerNotFoundError,
    ServerSuspendedError,
    UnprocessableEntityError,
)
from app.repositories.banned_word import BannedWordRepository
from app.repositories.channel_access import ChannelAccessRepository
from app.repositories.server import ServerRepository
from app.repositories.server_emoji import ServerEmojiRepository
from app.schemas.internal import ChannelEmojiResponse, MessageCheckResponse

MAX_BANNED_WORDS_PER_SERVER = 500
BLOCKED_REASON = "Tu mensaje no se envió porque contiene palabras prohibidas en este servidor."
EMOJI_UNAVAILABLE_REASON = "Tu mensaje no se envió porque usa un emoji que no está disponible en este servidor."

MANAGE_BANNED_WORDS_BITS = (
    Permission.ADMINISTRATOR.value | Permission.MANAGE_SERVER.value | Permission.MANAGE_MESSAGES.value
)


class BannedWordService:
    def __init__(self, repo: BannedWordRepository | None = None):
        self.repo = repo or BannedWordRepository()
        self.server_repo = ServerRepository()
        self.access_repo = ChannelAccessRepository()
        self.emoji_repo = ServerEmojiRepository()

    async def _require_moderator(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> None:
        server = await self.server_repo.get_server_by_id(db, server_id)
        if not server:
            raise ServerNotFoundError()
        if server.owner_id == user_id:
            return
        bitmasks = await self.server_repo.get_member_permission_bitmasks(db, server_id, user_id)
        if not any(mask & MANAGE_BANNED_WORDS_BITS for mask in bitmasks):
            raise ForbiddenError("Missing required permission: MANAGE_MESSAGES or MANAGE_SERVER")

    async def list_words(self, db: AsyncSession, server_id: uuid.UUID, user_id: str):
        await self._require_moderator(db, server_id, user_id)
        return await self.repo.list_words(db, server_id)

    async def add_word(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, word: str):
        await self._require_moderator(db, server_id, user_id)

        normalized = normalize(word)
        if not normalized or len(normalized) > 100:
            raise UnprocessableEntityError("The word is not valid.")
        if await self.repo.get_by_normalized(db, server_id, normalized):
            raise ConflictError("That word is already in the banned words list.")
        if await self.repo.count(db, server_id) >= MAX_BANNED_WORDS_PER_SERVER:
            raise BadRequestError(f"The list can have at most {MAX_BANNED_WORDS_PER_SERVER} words.")

        try:
            return await self.repo.add_word(db, server_id, word, normalized, created_by=user_id)
        except IntegrityError:
            await db.rollback()
            raise ConflictError("That word is already in the banned words list.") from None

    async def remove_word(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, word_id: uuid.UUID) -> None:
        await self._require_moderator(db, server_id, user_id)
        entry = await self.repo.get_by_id(db, server_id, word_id)
        if not entry:
            raise NotFoundError("Banned word not found.")
        await self.repo.remove_word(db, entry, removed_by=user_id)

    async def check_message(self, db: AsyncSession, channel_id: uuid.UUID, content: str) -> MessageCheckResponse:
        """Chat, antes de guardar un mensaje: ¿contiene alguna palabra prohibida del servidor del canal? ¿Y los
        emojis personalizados que usa (`<:nombre:id>`) están activos y son de este servidor? Si es así, los devuelve
        para que Chat los guarde en el mensaje."""
        channel = await self.access_repo.get_channel(db, channel_id)
        if not channel:
            raise ChannelNotFoundError()
        if await self.access_repo.is_server_suspended(db, channel.server_id):
            raise ServerSuspendedError()

        words = await self.repo.get_normalized_words(db, channel.server_id)
        if find_banned_words(content, words):
            return MessageCheckResponse(allowed=False, reason=BLOCKED_REASON)

        emojis = []
        for emoji_id in extract_emoji_ids(content):
            emoji = await self.emoji_repo.get_active_by_id(db, channel.server_id, emoji_id)
            if not emoji:
                return MessageCheckResponse(allowed=False, reason=EMOJI_UNAVAILABLE_REASON)
            emojis.append(
                ChannelEmojiResponse(id=emoji.id, name=emoji.name, image_url=emoji.image_url, animated=emoji.animated)
            )
        return MessageCheckResponse(allowed=True, emojis=emojis)
