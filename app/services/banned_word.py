import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.banned_words import find_banned_words, normalize
from app.core.emojis import extract_emoji_tokens, normalize_emoji_name, strip_emoji_tokens
from app.core.permissions import Permission
from app.exceptions import (
    BadRequestError,
    ChannelNotFoundError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PremiumRequiredError,
    ServerNotFoundError,
    ServerSuspendedError,
    UnprocessableEntityError,
)
from app.repositories.banned_word import BannedWordRepository
from app.repositories.channel_access import ChannelAccessRepository
from app.repositories.server import ServerRepository
from app.repositories.server_emoji import ServerEmojiRepository
from app.schemas.internal import ChannelEmojiResponse, MessageCheckResponse
from app.services.premium import is_premium
from app.services.server_emoji import usable_emoji

MAX_BANNED_WORDS_PER_SERVER = 500
BLOCKED_REASON = "Tu mensaje no se envió porque contiene palabras prohibidas en este servidor."
EMOJI_UNAVAILABLE_REASON = "Tu mensaje no se envió porque usa un emoji que no está disponible en este servidor."
PREMIUM_EMOJI_REASON = (
    "Tu mensaje no se envió: los emojis animados y los de otros servidores son un beneficio de Premium."
)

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

    async def check_message(
        self, db: AsyncSession, channel_id: uuid.UUID, content: str, user_id: str | None = None
    ) -> MessageCheckResponse:
        """Chat, antes de guardar un mensaje: ¿los emojis personalizados que usa (`<:nombre:id>`) los puede usar el
        autor en este canal (usable_emoji: de este servidor, o con Premium animados y de otros servidores suyos) y
        el nombre del token es el del emoji? Si es así, los devuelve para que Chat los guarde en el
        mensaje. ¿Y el texto contiene alguna palabra prohibida del servidor? Eso se mira sin los tokens: el nombre de
        un emoji lo puso quien lo subió, no quien escribe, y no tiene por qué impedir usarlo."""
        channel = await self.access_repo.get_channel(db, channel_id)
        if not channel:
            raise ChannelNotFoundError()
        if await self.access_repo.is_server_suspended(db, channel.server_id):
            raise ServerSuspendedError()

        # Cada token tiene que ser de un emoji activo de este servidor y llevar su nombre: así nadie esconde otra
        # palabra en el token, que no se revisa como texto
        found = {}
        emojis = []
        tokens = list(extract_emoji_tokens(content))
        premium = bool(tokens) and user_id is not None and await is_premium(db, user_id)
        for token_name, emoji_id in tokens:
            if emoji_id not in found:
                try:
                    emoji = await usable_emoji(db, self.emoji_repo, channel.server_id, emoji_id, user_id, premium)
                except PremiumRequiredError:
                    return MessageCheckResponse(allowed=False, reason=PREMIUM_EMOJI_REASON)
                except NotFoundError:
                    return MessageCheckResponse(allowed=False, reason=EMOJI_UNAVAILABLE_REASON)
                found[emoji_id] = emoji
                emojis.append(
                    ChannelEmojiResponse(
                        id=emoji.id, name=emoji.name, image_url=emoji.image_url, animated=emoji.animated
                    )
                )
            if normalize_emoji_name(token_name) != found[emoji_id].normalized_name:
                return MessageCheckResponse(allowed=False, reason=EMOJI_UNAVAILABLE_REASON)

        words = await self.repo.get_normalized_words(db, channel.server_id)
        if find_banned_words(strip_emoji_tokens(content), words):
            return MessageCheckResponse(allowed=False, reason=BLOCKED_REASON)

        return MessageCheckResponse(allowed=True, emojis=emojis)
