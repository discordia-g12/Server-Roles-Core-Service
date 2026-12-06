import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions import ServerNotFoundError
from app.models.role import Role
from app.models.role_assignment import RoleAssignment
from app.models.server import Server
from app.models.server_member import ServerMember
from app.services.channel_access import MODERATION_BITS


async def get_moderator_ids(db: AsyncSession, server_id: uuid.UUID) -> list[str]:
    """Quiénes moderan el servidor: el dueño y los miembros con algún permiso de moderación en sus roles (los mismos
    bits que `can_moderate` de /permissions). Notification les avisa de un reporte nuevo. 404 si no existe."""
    owner_id = await db.scalar(select(Server.owner_id).where(Server.id == server_id))
    if owner_id is None:
        raise ServerNotFoundError()

    rows = await db.execute(
        select(ServerMember.user_id, Role.permissions_bitmask)
        .join(RoleAssignment, RoleAssignment.server_member_id == ServerMember.id)
        .join(Role, Role.id == RoleAssignment.role_id)
        .where(ServerMember.server_id == server_id)
    )
    permissions: dict[str, int] = defaultdict(int)
    for user_id, bitmask in rows.all():
        permissions[user_id] |= bitmask

    moderators = {user_id for user_id, bits in permissions.items() if bits & MODERATION_BITS}
    moderators.add(owner_id)
    return sorted(moderators)
