import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.server import Server
from app.models.server_member import ServerMember
from app.schemas.internal import CaseServerResponse, UserServerEntry, UserServersResponse
from app.services.server_suspension import ServerSuspensionService


class CaseFileService:
    """Datos de Server-Roles para los expedientes del backoffice (los arma Notification-Audit-Metrics).

    Solo lectura: no cambia nada ni publica eventos. Los suspendidos se incluyen: el staff los investiga igual.
    """

    async def get_user_servers(self, db: AsyncSession, user_id: str) -> UserServersResponse:
        """Los servidores donde el usuario es miembro (el dueño también lo es), del ingreso más reciente al más
        viejo. Lista vacía si no está en ninguno o si el id no existe: Server-Roles no conoce a los usuarios."""
        member_count = (
            select(func.count())
            .select_from(ServerMember)
            .where(ServerMember.server_id == Server.id)
            .correlate(Server)
            .scalar_subquery()
        )
        rows = await db.execute(
            select(Server, ServerMember.joined_at, member_count)
            .join(ServerMember, ServerMember.server_id == Server.id)
            .where(ServerMember.user_id == user_id)
            .order_by(ServerMember.joined_at.desc(), Server.id)
        )
        servers = [
            UserServerEntry(
                id=server.id,
                name=server.name,
                icon_url=server.icon_url,
                is_owner=server.owner_id == user_id,
                joined_at=joined_at,
                member_count=int(count or 0),
                is_suspended=server.is_suspended,
            )
            for server, joined_at, count in rows.all()
        ]
        return UserServersResponse(user_id=user_id, servers=servers)

    async def get_server_summary(self, db: AsyncSession, server_id: uuid.UUID) -> CaseServerResponse:
        """El servidor como lo muestra el backoffice, más su nivel de mejoras. 404 si no existe (o se borró)."""
        suspension = ServerSuspensionService()
        server = await suspension._get(db, server_id)
        base = await suspension._to_response(db, server)
        return CaseServerResponse(**base.model_dump(), description=server.description, boost_level=server.boost_level)
