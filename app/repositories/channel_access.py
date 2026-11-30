import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from app.models.category import Category
from app.models.channel import Channel
from app.models.channel_permission_override import ChannelPermissionOverride
from app.models.role import Role
from app.models.role_assignment import RoleAssignment
from app.models.server import Server
from app.models.server_ban import ServerBan
from app.models.server_member import ServerMember
from app.models.server_mute import ServerMute


class ChannelAccessRepository:
    """Consultas para calcular qué puede hacer un usuario en un canal (endpoints /internal)."""

    async def get_channel(self, db: AsyncSession, channel_id: uuid.UUID) -> Channel | None:
        return await db.scalar(select(Channel).where(Channel.id == channel_id))

    async def get_member(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> ServerMember | None:
        return await db.scalar(
            select(ServerMember).where(ServerMember.server_id == server_id, ServerMember.user_id == user_id)
        )

    async def is_banned(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> bool:
        ban_id = await db.scalar(
            select(ServerBan.id).where(ServerBan.server_id == server_id, ServerBan.user_id == user_id)
        )
        return ban_id is not None

    async def is_server_suspended(self, db: AsyncSession, server_id: uuid.UUID) -> bool:
        return await db.scalar(select(Server.suspended_at).where(Server.id == server_id)) is not None

    async def get_boost_level(self, db: AsyncSession, server_id: uuid.UUID) -> int:
        return await db.scalar(select(Server.boost_level).where(Server.id == server_id)) or 0

    async def get_owner_id(self, db: AsyncSession, server_id: uuid.UUID) -> str | None:
        return await db.scalar(select(Server.owner_id).where(Server.id == server_id))

    async def get_member_roles(self, db: AsyncSession, member_id: uuid.UUID) -> list[tuple[uuid.UUID, int]]:
        """(role_id, permissions_bitmask) de cada rol del miembro."""
        result = await db.execute(
            select(Role.id, Role.permissions_bitmask)
            .join(RoleAssignment, RoleAssignment.role_id == Role.id)
            .where(RoleAssignment.server_member_id == member_id)
        )
        return [(role_id, bitmask) for role_id, bitmask in result.all()]

    async def get_mentionable_role_ids(self, db: AsyncSession, server_id: uuid.UUID) -> list[uuid.UUID]:
        """Roles del servidor menos el por defecto (a ese se lo menciona con @everyone)."""
        result = await db.execute(
            select(Role.id).where(Role.server_id == server_id, Role.is_default.is_(False))
        )
        return list(result.scalars().all())

    async def get_user_role_ids(self, db: AsyncSession, user_id: str) -> list[uuid.UUID]:
        """Roles del usuario en todos los servidores donde es miembro, menos los por defecto."""
        result = await db.execute(
            select(Role.id)
            .join(RoleAssignment, RoleAssignment.role_id == Role.id)
            .join(ServerMember, ServerMember.id == RoleAssignment.server_member_id)
            .where(ServerMember.user_id == user_id, Role.is_default.is_(False))
        )
        return list(result.scalars().all())

    async def get_channel_overrides(
        self, db: AsyncSession, channel_id: uuid.UUID, member_id: uuid.UUID, role_ids: list[uuid.UUID]
    ) -> list[ChannelPermissionOverride]:
        """Reglas del canal que aplican al miembro: las suyas y las de sus roles."""
        conditions = [ChannelPermissionOverride.server_member_id == member_id]
        if role_ids:
            conditions.append(ChannelPermissionOverride.role_id.in_(role_ids))
        result = await db.execute(
            select(ChannelPermissionOverride).where(
                ChannelPermissionOverride.channel_id == channel_id,
                or_(*conditions),
            )
        )
        return list(result.scalars().all())

    async def get_overrides_for_channels(
        self, db: AsyncSession, channel_ids: list[uuid.UUID], member_id: uuid.UUID, role_ids: list[uuid.UUID]
    ) -> list[ChannelPermissionOverride]:
        """Como get_channel_overrides, pero para varios canales en una sola consulta."""
        if not channel_ids:
            return []
        conditions = [ChannelPermissionOverride.server_member_id == member_id]
        if role_ids:
            conditions.append(ChannelPermissionOverride.role_id.in_(role_ids))
        result = await db.execute(
            select(ChannelPermissionOverride).where(
                ChannelPermissionOverride.channel_id.in_(channel_ids),
                or_(*conditions),
            )
        )
        return list(result.scalars().all())

    async def get_members_by_user_ids(
        self, db: AsyncSession, server_id: uuid.UUID, user_ids: list[str]
    ) -> list[tuple[uuid.UUID, str]]:
        """(member_id, user_id) de los usuarios que son miembros del servidor, en una sola consulta."""
        if not user_ids:
            return []
        result = await db.execute(
            select(ServerMember.id, ServerMember.user_id).where(
                ServerMember.server_id == server_id, ServerMember.user_id.in_(user_ids)
            )
        )
        return [(member_id, user_id) for member_id, user_id in result.all()]

    async def get_banned_user_ids(self, db: AsyncSession, server_id: uuid.UUID, user_ids: list[str]) -> set[str]:
        """Los usuarios de la lista que están baneados del servidor."""
        if not user_ids:
            return set()
        result = await db.execute(
            select(ServerBan.user_id).where(ServerBan.server_id == server_id, ServerBan.user_id.in_(user_ids))
        )
        return set(result.scalars().all())

    async def get_roles_for_members(
        self, db: AsyncSession, member_ids: list[uuid.UUID]
    ) -> list[tuple[uuid.UUID, uuid.UUID, int]]:
        """(member_id, role_id, permissions_bitmask) de los roles de varios miembros, en una sola consulta."""
        if not member_ids:
            return []
        result = await db.execute(
            select(RoleAssignment.server_member_id, Role.id, Role.permissions_bitmask)
            .join(Role, RoleAssignment.role_id == Role.id)
            .where(RoleAssignment.server_member_id.in_(member_ids))
        )
        return [(member_id, role_id, bitmask) for member_id, role_id, bitmask in result.all()]

    async def get_channel_overrides_for_members(
        self, db: AsyncSession, channel_id: uuid.UUID, member_ids: list[uuid.UUID], role_ids: list[uuid.UUID]
    ) -> list[ChannelPermissionOverride]:
        """Reglas del canal para varios miembros y sus roles, en una sola consulta."""
        conditions = [ChannelPermissionOverride.server_member_id.in_(member_ids)]
        if role_ids:
            conditions.append(ChannelPermissionOverride.role_id.in_(role_ids))
        result = await db.execute(
            select(ChannelPermissionOverride).where(
                ChannelPermissionOverride.channel_id == channel_id, or_(*conditions)
            )
        )
        return list(result.scalars().all())

    async def get_text_channels_in_sidebar_order(self, db: AsyncSession, server_id: uuid.UUID) -> list[Channel]:
        """Canales de texto en el orden de la barra lateral: primero los sin categoría, después cada
        categoría por su posición, y adentro por la posición del canal."""
        result = await db.execute(
            select(Channel)
            .outerjoin(Category, Category.id == Channel.category_id)
            .where(Channel.server_id == server_id, Channel.type == "text")
            .order_by(Channel.category_id.is_not(None), Category.position, Channel.position, Channel.id)
        )
        return list(result.scalars().all())

    async def get_role_overrides_for_channels(
        self, db: AsyncSession, channel_ids: list[uuid.UUID], role_id: uuid.UUID
    ) -> list[ChannelPermissionOverride]:
        """Reglas de un rol en varios canales, en una sola consulta."""
        if not channel_ids:
            return []
        result = await db.execute(
            select(ChannelPermissionOverride).where(
                ChannelPermissionOverride.channel_id.in_(channel_ids),
                ChannelPermissionOverride.role_id == role_id,
            )
        )
        return list(result.scalars().all())

    async def get_active_mute(self, db: AsyncSession, server_id: uuid.UUID, user_id: str) -> ServerMute | None:
        """Mute vigente: sin vencimiento o que todavía no venció."""
        return await db.scalar(
            select(ServerMute).where(
                ServerMute.server_id == server_id,
                ServerMute.user_id == user_id,
                or_(ServerMute.expires_at.is_(None), ServerMute.expires_at > func.now()),
            )
        )
