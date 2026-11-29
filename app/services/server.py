import asyncio
import logging
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.boosts import ANIMATED_ICON_LEVEL, BANNER_LEVEL, VANITY_INVITE_LEVEL
from app.core.permissions import Permission
from app.exceptions import (
    BadRequestError,
    BoostLevelRequiredError,
    ForbiddenError,
    MissingServerPermissionError,
    ServerNotFoundError,
    UnprocessableEntityError,
    VanityCodeTakenError,
)
from app.models.server_invite import ServerInvite
from app.models.server_member import ServerMember
from app.repositories.server import ServerRepository
from app.schemas.admin import DeletedServerResponse
from app.schemas.server import ServerUpdate
from app.services import storage
from app.services.channel_access import ChannelAccessService, to_utc_iso
from app.services.image import BANNER_SIZE, ICON_SIZE, normalize_image

logger = logging.getLogger(__name__)

ICONS_PREFIX = "server-icons"
# Dentro de server-icons/: es el único prefijo que el usuario IAM del servicio puede escribir y que el bucket
# publica (infra/terraform/locals.tf, media_writers). Un prefijo propio necesitaría un apply de Terraform.
BANNERS_PREFIX = f"{ICONS_PREFIX}/banners"
# Código de la invitación propia (nivel 3): de 3 a 16 caracteres, minúsculas, números y guiones (no al borde)
VANITY_CODE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,14}[a-z0-9]$")


def _to_naive_utc(value: datetime) -> datetime:
    """Las columnas son TIMESTAMP sin zona, guardadas en UTC."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


class ServerService:
    def __init__(self, repo: ServerRepository):
        self.repo = repo

    async def get_user_servers(self, db: AsyncSession, user_id: str):
        servers = await self.repo.get_user_servers(db, user_id)
        return await ChannelAccessService().attach_my_permissions(db, servers, user_id)

    async def get_mutual_servers(self, db: AsyncSession, viewer_id: str, other_user_id: str):
        return await self.repo.get_mutual_servers(db, viewer_id, other_user_id)

    async def _with_my_permissions(self, db: AsyncSession, server, user_id: str):
        """El servidor con my_permissions de quien pide (las respuestas de servidor siempre lo traen)."""
        await ChannelAccessService().attach_my_permissions(db, [server], user_id)
        return server

    async def create_server(
        self,
        db: AsyncSession,
        owner_id: str,
        server_name: str,
        icon: UploadFile | None,
    ):
        icon_url = None
        if icon is not None:
            # El ícono se sube antes de crear el servidor: si S3 falla, no queda un servidor a medias
            image = normalize_image(await icon.read())
            icon_url = await asyncio.to_thread(storage.upload_image, image, ICONS_PREFIX)

        try:
            server = await self.repo.create_server_with_defaults(db, owner_id, server_name, icon_url)
        except Exception:
            # Si falla la base, el ícono recién subido no lo referencia nadie
            await asyncio.to_thread(storage.delete_image, icon_url)
            raise
        return await self._with_my_permissions(db, server, owner_id)

    async def _get_manageable_server(self, db: AsyncSession, server_id: uuid.UUID, user_id: str):
        """El servidor, si el usuario es el dueño o tiene MANAGE_SERVER o ADMINISTRATOR en algún rol."""
        server = await self.repo.get_server_by_id(db, server_id)
        if not server:
            raise ServerNotFoundError()
        if server.owner_id == user_id:
            return server

        required = Permission.ADMINISTRATOR.value | Permission.MANAGE_SERVER.value
        bitmasks = await self.repo.get_member_permission_bitmasks(db, server_id, user_id)
        if not any(mask & required for mask in bitmasks):
            raise MissingServerPermissionError()
        return server

    async def update_server(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, data: ServerUpdate):
        """Cambia nombre y/o descripción. Si no cambia nada, no guarda ni emite server.updated."""
        server = await self._get_manageable_server(db, server_id, user_id)
        changes = {field: value for field, value in data.changes().items() if getattr(server, field) != value}
        if not changes:
            return await self._with_my_permissions(db, server, user_id)

        try:
            updated = await self.repo.update_server(db, server, changes, updated_by=user_id)
        except Exception:
            await db.rollback()
            raise
        return await self._with_my_permissions(db, updated, user_id)

    async def _replace_image(
        self,
        db: AsyncSession,
        server,
        file: UploadFile,
        field: str,
        prefix: str,
        size,
        save,
        user_id: str,
        allow_animated: bool = False,
    ):
        """Sube la imagen nueva, la guarda y recién después borra la anterior. Si falla la base, borra la que
        subió (no la referencia nadie) y el servidor queda como estaba."""
        previous_url = getattr(server, field)

        image = normalize_image(await file.read(), size, allow_animated=allow_animated)
        new_url = await asyncio.to_thread(storage.upload_image, image, prefix)
        try:
            updated = await save(db, server, new_url, updated_by=user_id)
        except Exception:
            await db.rollback()
            await asyncio.to_thread(storage.delete_image, new_url)
            raise

        if previous_url:
            await asyncio.to_thread(storage.delete_image, previous_url)
        return updated

    async def _remove_image(self, db: AsyncSession, server, field: str, save, user_id: str):
        """Quita la imagen y borra el archivo. Sin imagen no hace nada (ni emite el evento)."""
        previous_url = getattr(server, field)
        if previous_url is None:
            return server

        updated = await save(db, server, None, updated_by=user_id)
        await asyncio.to_thread(storage.delete_image, previous_url)
        return updated

    async def update_icon(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, icon: UploadFile):
        """Reemplaza el ícono (cuadrado de 256 px). Con nivel 1 de boost puede ser animado (GIF o WebP animado)."""
        server = await self._get_manageable_server(db, server_id, user_id)
        updated = await self._replace_image(
            db,
            server,
            icon,
            "icon_url",
            ICONS_PREFIX,
            ICON_SIZE,
            self.repo.set_icon,
            user_id,
            allow_animated=server.boost_level >= ANIMATED_ICON_LEVEL,
        )
        return await self._with_my_permissions(db, updated, user_id)

    async def remove_icon(self, db: AsyncSession, server_id: uuid.UUID, user_id: str):
        """Quita el ícono (el servidor vuelve a mostrar sus iniciales) y borra el archivo."""
        server = await self._get_manageable_server(db, server_id, user_id)
        updated = await self._remove_image(db, server, "icon_url", self.repo.set_icon, user_id)
        return await self._with_my_permissions(db, updated, user_id)

    async def update_banner(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, banner: UploadFile):
        """Reemplaza el banner (16:9, 960x540). Es beneficio del nivel 2 de boost: sin el nivel, 403. Un banner que
        ya estaba se conserva aunque el servidor baje de nivel, y quitarlo se puede siempre."""
        server = await self._get_manageable_server(db, server_id, user_id)
        if server.boost_level < BANNER_LEVEL:
            raise BoostLevelRequiredError(BANNER_LEVEL, "Server banner")
        updated = await self._replace_image(
            db, server, banner, "banner_url", BANNERS_PREFIX, BANNER_SIZE, self.repo.set_banner, user_id
        )
        return await self._with_my_permissions(db, updated, user_id)

    async def remove_banner(self, db: AsyncSession, server_id: uuid.UUID, user_id: str):
        """Quita el banner y borra el archivo."""
        server = await self._get_manageable_server(db, server_id, user_id)
        updated = await self._remove_image(db, server, "banner_url", self.repo.set_banner, user_id)
        return await self._with_my_permissions(db, updated, user_id)

    async def set_vanity_invite(self, db: AsyncSession, server_id: uuid.UUID, user_id: str, code: str):
        """
        Invitación propia (vanity URL), beneficio del nivel 3 de boost: el servidor elige el código, sin límite de
        usos ni vencimiento, y se une con el mismo POST /invites/{code}/join. Reemplaza la anterior si había.
        """
        server = await self._get_manageable_server(db, server_id, user_id)
        if server.boost_level < VANITY_INVITE_LEVEL:
            raise BoostLevelRequiredError(VANITY_INVITE_LEVEL, "A custom invite URL")
        code = code.strip().lower()
        if not VANITY_CODE_PATTERN.match(code):
            raise UnprocessableEntityError(
                "The invite code must be 3 to 16 characters: lowercase letters, numbers and inner hyphens.",
                invalid_params=[{"name": "code", "reason": "invalid format"}],
            )
        if code == server.vanity_invite_code:
            return await self._with_my_permissions(db, server, user_id)

        existing = await self.repo.get_invite(db, code)
        if existing and not (existing.server_id == server.id and existing.is_vanity):
            raise VanityCodeTakenError()

        await self.repo.delete_vanity_invites(db, server.id)
        db.add(ServerInvite(code=code, server_id=server.id, inviter_id=user_id, is_vanity=True))
        try:
            # Guarda la invitación y el código del servidor juntos, y avisa con server.updated
            updated = await self.repo.update_server(db, server, {"vanity_invite_code": code}, updated_by=user_id)
        except IntegrityError:
            # Otro servidor lo tomó entre la verificación y el commit
            await db.rollback()
            raise VanityCodeTakenError() from None
        return await self._with_my_permissions(db, updated, user_id)

    async def remove_vanity_invite(self, db: AsyncSession, server_id: uuid.UUID, user_id: str):
        """Quita la invitación propia: el código queda libre para cualquiera."""
        server = await self._get_manageable_server(db, server_id, user_id)
        if server.vanity_invite_code is None:
            return await self._with_my_permissions(db, server, user_id)
        await self.repo.delete_vanity_invites(db, server.id)
        updated = await self.repo.update_server(db, server, {"vanity_invite_code": None}, updated_by=user_id)
        return await self._with_my_permissions(db, updated, user_id)

    async def get_member_user_ids(self, db: AsyncSession, server_id: uuid.UUID) -> list[str]:
        """Miembros del servidor (endpoint interno, para que Chat avise un cambio por el inbox)."""
        if not await self.repo.get_server_by_id(db, server_id):
            raise ServerNotFoundError()
        return await self.repo.get_member_user_ids(db, server_id)

    async def get_servers_created_metrics(self, db: AsyncSession, start: datetime, end: datetime) -> dict[str, Any]:
        """Métrica global del backoffice (endpoint interno). Período [start, end); una fecha sin zona se toma
        como UTC. 400 si start >= end."""
        start_utc = _to_naive_utc(start)
        end_utc = _to_naive_utc(end)
        if start_utc >= end_utc:
            raise BadRequestError("'from' must be earlier than 'to'.")
        count = await self.repo.count_servers_created(db, start_utc, end_utc)
        return {"from": to_utc_iso(start_utc), "to": to_utc_iso(end_utc), "serversCreated": count}

    async def get_server_activity_metrics(
        self, db: AsyncSession, server_id: uuid.UUID, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """Insumos internos para métricas de actividad de un servidor en [start, end)."""
        start_utc = _to_naive_utc(start)
        end_utc = _to_naive_utc(end)
        if start_utc >= end_utc:
            raise BadRequestError("'from' must be earlier than 'to'.")
        if not await self.repo.get_server_by_id(db, server_id):
            raise ServerNotFoundError()
        data = await self.repo.get_server_activity_inputs(db, server_id, start_utc, end_utc)
        return {
            "serverId": str(server_id),
            "from": to_utc_iso(start_utc),
            "to": to_utc_iso(end_utc),
            "channelIds": data["channel_ids"],
            "newMembers": data["new_members"],
            "dailyNewMembers": data["daily_new_members"],
        }

    async def _delete_server_and_images(
        self,
        db: AsyncSession,
        server,
        *,
        deleted_by: str,
        reason: str | None = None,
    ) -> None:
        image_urls = [url for url in (server.icon_url, server.banner_url) if url]
        await self.repo.delete_server(db, server, deleted_by=deleted_by, reason=reason)

        for url in image_urls:
            await asyncio.to_thread(storage.delete_image, url)

    async def delete_server(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> None:
        server = await self.repo.get_server_by_id(db, server_id)
        if not server:
            raise ServerNotFoundError()
        if server.owner_id != user_id:
            raise ForbiddenError("Only the server owner can delete this server.")

        await self._delete_server_and_images(db, server, deleted_by=user_id)

    async def delete_server_by_staff(
        self,
        db: AsyncSession,
        server_id: uuid.UUID,
        staff_user_id: str,
        reason: str | None = None,
    ) -> DeletedServerResponse:
        """Elimina un servidor desde el backoffice sin depender de su dueño ni sus administradores."""
        server = await self.repo.get_server_by_id(db, server_id)
        if not server:
            raise ServerNotFoundError()

        member_count = await db.scalar(
            select(func.count()).select_from(ServerMember).where(ServerMember.server_id == server.id)
        )
        server_name = server.name
        owner_id = server.owner_id
        deleted_at = datetime.now(UTC).replace(tzinfo=None)

        await self._delete_server_and_images(db, server, deleted_by=staff_user_id, reason=reason)
        logger.info("server_deleted_by_staff server_id=%s deleted_by=%s", server_id, staff_user_id)
        return DeletedServerResponse(
            id=server_id,
            name=server_name,
            owner_id=owner_id,
            member_count=int(member_count or 0),
            deleted_by=staff_user_id,
            reason=reason,
            deleted_at=deleted_at,
        )

    async def leave_server(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> None:
        server = await self.repo.get_server_by_id(db, server_id)
        if not server:
            raise ServerNotFoundError()
        
        if server.owner_id == user_id:
            raise BadRequestError("Owners cannot leave their own server directly. Transfer ownership or delete the server first.")  # noqa: E501
            
        member = await self.repo.get_server_member(db, server_id, user_id)
        if not member:
            raise BadRequestError("You are not a member of this server.")
            
        await self.repo.remove_member(db, member)

    async def get_server_members(
        self, db: AsyncSession, server_id: uuid.UUID, user_id: str, limit: int, offset: int
    ) -> dict:
        server = await self.repo.get_server_by_id(db, server_id)
        if not server:
            raise HTTPException(status_code=404, detail="Server not found.")
        if not await self.repo.is_member(db, server_id, user_id):
            raise HTTPException(status_code=403, detail="You are not a member of this server.")

        items, total = await self.repo.get_members_page(db, server_id, limit, offset)
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    async def get_member_growth(
        self,
        db: AsyncSession,
        server_id: uuid.UUID,
        user_id: str,
        start_date: date | None = None,
        end_date: date | None = None,
        days: int | None = None,
    ) -> dict[str, Any]:
        """Consulta el gráfico de crecimiento de miembros (requiere MANAGE_SERVER, ADMINISTRATOR o dueño)."""
        await self._get_manageable_server(db, server_id, user_id)

        today = datetime.now(UTC).date()
        if start_date is not None and end_date is not None:
            if start_date > end_date:
                raise UnprocessableEntityError(detail="start_date cannot be after end_date")
            resolved_start = start_date
            resolved_end = end_date
        elif days is not None:
            resolved_end = today
            resolved_start = today - timedelta(days=max(0, days - 1))
        else:
            resolved_end = today
            resolved_start = today - timedelta(days=29)

        return await self.repo.get_member_growth(db, server_id, resolved_start, resolved_end)
