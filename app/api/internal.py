import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.repositories.role import RoleRepository
from app.repositories.server import ServerRepository
from app.schemas.internal import (
    CanConnectResponse,
    CanSendResponse,
    CaseServerResponse,
    ChannelAccessResponse,
    ChannelEmojiResponse,
    ChannelViewersRequest,
    ChannelViewersResponse,
    MessageCheckRequest,
    MessageCheckResponse,
    ModeratorIdsResponse,
    RoleMemberIdsResponse,
    ServerActivityMetricsInternalResponse,
    ServerMemberIdsResponse,
    ServerPermissionsResponse,
    ServersCreatedMetricsResponse,
    UserPremiumResponse,
    UserServersResponse,
    VisibleChannelsResponse,
)
from app.services.banned_word import BannedWordService
from app.services.case_file import CaseFileService
from app.services.channel_access import ChannelAccessService, to_utc_iso
from app.services.moderators import get_moderator_ids
from app.services.premium import premium_until
from app.services.role import RoleService
from app.services.server import ServerService
from app.services.server_emoji import ServerEmojiService

# Endpoints que consultan Chat, Voice y Notification-Audit-Metrics (nodo realtime) por el puerto 8002.
# No pasan por Kong.
router = APIRouter(prefix="/internal", tags=["internal"])


@router.get("/channels/{channel_id}/access", response_model=ChannelAccessResponse, status_code=200)
async def channel_access(
    channel_id: uuid.UUID,
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Chat: abrir el WebSocket y leer el historial. 404 canal inexistente; 403 no miembro, baneado o sin
    VIEW_CHANNELS; 200 con `can_send`, `muted_until`, `can_mention_everyone`, `mentionable_role_ids`,
    `boost_level` y `premium` (del usuario)."""
    return await ChannelAccessService().get_text_channel_access(db, channel_id, user_id)


@router.post("/channels/{channel_id}/viewers", response_model=ChannelViewersResponse, status_code=200)
async def channel_viewers(
    channel_id: uuid.UUID,
    body: ChannelViewersRequest,
    db: AsyncSession = Depends(get_db),
):
    """Notification: de estos usuarios, cuáles pueden ver el canal (para no mandar previews de canales
    privados). Máximo 5000 ids (422 si hay más). 404 canal inexistente; 200 con el subconjunto que lo ve."""
    return await ChannelAccessService().filter_channel_viewers(db, channel_id, body.user_ids)


@router.get("/users/{user_id}/visible-channels", response_model=VisibleChannelsResponse, status_code=200)
async def visible_channels(
    user_id: str,
    server_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Chat: los canales de texto que el usuario puede ver y sus roles, para calcular no leídos y menciones.
    Con `server_id`, solo los de ese servidor (búsqueda de mensajes). 200 con listas vacías si no es miembro
    de ningún servidor (o de ese)."""
    return await ChannelAccessService().get_visible_text_channels(db, user_id, server_id)


@router.get("/channels/{channel_id}/can-send", response_model=CanSendResponse, status_code=200)
async def can_send_message(
    channel_id: uuid.UUID,
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Deprecado: Chat usa /access. Se borra cuando no quede ninguna versión de Chat que lo llame."""
    return await ChannelAccessService().check_can_send(db, channel_id, user_id)


@router.get("/channels/{channel_id}/can-connect", response_model=CanConnectResponse, status_code=200)
async def can_connect(
    channel_id: uuid.UUID,
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Voice: unirse a un canal de voz (CONNECT)."""
    return await ChannelAccessService().check_can_connect(db, channel_id, user_id)


@router.get("/servers/{server_id}/member-ids", response_model=ServerMemberIdsResponse, status_code=200)
async def server_member_ids(
    server_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Chat: a quién avisarle por el inbox que cambió la configuración del servidor (server.updated).
    404 si el servidor no existe."""
    user_ids = await ServerService(ServerRepository()).get_member_user_ids(db, server_id)
    return {"server_id": str(server_id), "user_ids": user_ids}


@router.get("/servers/{server_id}/roles/{role_id}/member-ids", response_model=RoleMemberIdsResponse, status_code=200)
async def role_member_ids(
    server_id: uuid.UUID,
    role_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Notification: a quién avisarle de una mención de rol (`mention_role_ids` de chat.message.created).
    404 si el servidor no existe o el rol no es de ese servidor."""
    user_ids = await RoleService(RoleRepository()).get_member_user_ids_by_role(db, server_id, role_id)
    return {"server_id": str(server_id), "role_id": str(role_id), "user_ids": user_ids}


@router.get(
    "/servers/{server_id}/members/{user_id}/permissions",
    response_model=ServerPermissionsResponse,
    status_code=200,
)
async def server_member_permissions(
    server_id: uuid.UUID,
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Notification-Audit-Metrics: verificar si un usuario tiene permisos de moderación en el servidor."""
    return await ChannelAccessService().get_server_permissions(db, server_id, user_id)


@router.get("/metrics/servers", response_model=ServersCreatedMetricsResponse, status_code=200)
async def servers_created_metrics(
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    db: AsyncSession = Depends(get_db),
):
    """Notification-Audit-Metrics: servidores creados en [from, to) para las métricas globales del backoffice.
    Fechas ISO 8601 (sin zona se toman como UTC). 400 si from >= to; 422 si no son fechas."""
    return await ServerService(ServerRepository()).get_servers_created_metrics(db, from_, to)


@router.get("/metrics/servers/{server_id}", response_model=ServerActivityMetricsInternalResponse, status_code=200)
async def server_activity_metrics(
    server_id: uuid.UUID,
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    db: AsyncSession = Depends(get_db),
):
    """Notification-Audit-Metrics: canales y nuevos miembros de un servidor en [from, to)."""
    return await ServerService(ServerRepository()).get_server_activity_metrics(db, server_id, from_, to)


@router.get("/channels/{channel_id}/emojis/{emoji_id}", response_model=ChannelEmojiResponse, status_code=200)
async def channel_emoji(
    channel_id: uuid.UUID,
    emoji_id: uuid.UUID,
    user_id: str | None = Query(default=None, max_length=255),
    db: AsyncSession = Depends(get_db),
):
    """Chat, al reaccionar con un emoji personalizado: si `user_id` lo puede usar en este canal (del servidor del
    canal; con Premium también animados y de otros servidores suyos). 404 canal o emoji inexistente (también uno
    eliminado o de un servidor ajeno); 403 servidor suspendido o `premium-required`; 200 con `name`, `image_url`
    y `animated`. Sin `user_id` (un Chat anterior), solo los del servidor del canal, animados o no."""
    return await ServerEmojiService().get_channel_emoji(db, channel_id, emoji_id, user_id)


@router.post("/channels/{channel_id}/check-message", response_model=MessageCheckResponse, status_code=200)
async def check_message(
    channel_id: uuid.UUID,
    body: MessageCheckRequest,
    db: AsyncSession = Depends(get_db),
):
    """Chat: antes de guardar un mensaje, si contiene palabras prohibidas del servidor o un emoji personalizado
    (`<:nombre:id>`) que el autor (`user_id`) no puede usar: ajeno, o de otro servidor suyo o animado sin
    Premium. 404 canal inexistente; 403 servidor suspendido; 200 con `allowed` y, si es false, el `reason` para el
    autor; si es true, `emojis` con los que usa el texto."""
    return await BannedWordService().check_message(db, channel_id, body.content, body.user_id)


@router.get("/users/{user_id}/premium", response_model=UserPremiumResponse, status_code=200)
async def user_premium(user_id: str, db: AsyncSession = Depends(get_db)):
    """Chat: si el usuario tiene Premium, para el límite de adjuntos en mensajes directos (no hay canal de
    servidor que consultar). 200 siempre; `premium_until` null si no tiene."""
    until = await premium_until(db, user_id)
    return UserPremiumResponse(
        user_id=user_id, premium=until is not None, premium_until=to_utc_iso(until) if until else None
    )


@router.get("/users/{user_id}/servers", response_model=UserServersResponse, status_code=200)
async def user_servers(
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Notification-Audit-Metrics, expediente de un usuario: los servidores donde es miembro, con si es el dueño,
    cuándo entró y si están suspendidos. 200 con lista vacía si no está en ninguno."""
    return await CaseFileService().get_user_servers(db, user_id)


@router.get("/servers/{server_id}/summary", response_model=CaseServerResponse, status_code=200)
async def server_summary(
    server_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Notification-Audit-Metrics, expediente de un servidor: dueño, miembros, suspensión y nivel de mejoras.
    404 si no existe."""
    return await CaseFileService().get_server_summary(db, server_id)


@router.get("/servers/{server_id}/moderator-ids", response_model=ModeratorIdsResponse, status_code=200)
async def server_moderator_ids(
    server_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Notification-Audit-Metrics: a quién avisarle de un reporte nuevo del servidor (el dueño y los miembros con
    permisos de moderación). 404 si el servidor no existe."""
    return {"server_id": str(server_id), "user_ids": await get_moderator_ids(db, server_id)}
