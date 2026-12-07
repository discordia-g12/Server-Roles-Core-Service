import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.admin import AdminServerResponse

MAX_VIEWER_CANDIDATES = 5000


class ChannelAccessResponse(BaseModel):
    server_id: str
    # SEND_MESSAGES y sin mute vigente
    can_send: bool
    # ISO 8601 en UTC con "Z". Solo si el mute es lo único que le impide escribir; si no, null
    muted_until: str | None = None
    # MENTION_EVERYONE en el canal: sin esto, @everyone y las menciones de rol quedan como texto plano
    can_mention_everyone: bool = False
    # Nivel de boost del servidor: Chat lo usa para el límite de adjuntos (25 MB desde el nivel 2)
    boost_level: int = 0
    # Si el usuario tiene Premium: Chat lo usa para el límite de adjuntos (50 MB)
    premium: bool = False
    # Roles del servidor que se pueden mencionar (todos menos el por defecto, que es @everyone)
    mentionable_role_ids: list[str] = []
    # MANAGE_MESSAGES en el canal: autoriza a moderadores a borrar mensajes de otros
    can_manage_messages: bool = False
    # ADD_REACTIONS en el canal: autoriza a agregar reacciones
    can_add_reactions: bool = False


class VisibleChannelsResponse(BaseModel):
    # Canales de texto con VIEW_CHANNELS, de todos los servidores donde es miembro (o solo del pedido)
    channel_ids: list[str]
    # Roles del usuario en esos servidores, sin el por defecto: Chat cuenta con esto las menciones de rol
    role_ids: list[str] = []


class ChannelViewersRequest(BaseModel):
    # Ids de usuario a filtrar (los mismos que /access?user_id=)
    user_ids: list[str] = Field(max_length=MAX_VIEWER_CANDIDATES)


class ChannelViewersResponse(BaseModel):
    # Subconjunto de los pedidos que hoy puede ver el canal, sin duplicados y sin orden garantizado
    user_ids: list[str]


class CanSendResponse(BaseModel):
    can_send: bool = True
    server_id: str


class CanConnectResponse(BaseModel):
    can_connect: bool = True
    server_id: str
    # Qué puede publicar en la llamada: Voice lo pasa al token de LiveKit
    # SPEAK y sin mute vigente
    can_speak: bool
    can_video: bool
    can_screen_share: bool


class ServerPermissionsResponse(BaseModel):
    server_id: str
    user_id: str
    is_owner: bool
    can_moderate: bool
    permissions_bitmask: int


class ServerMemberIdsResponse(BaseModel):
    server_id: str
    # Ids de usuario de todos los miembros, incluido el dueño
    user_ids: list[str]


class ModeratorIdsResponse(BaseModel):
    server_id: str
    # El dueño y los miembros con algún permiso de moderación, sin duplicados
    user_ids: list[str]


class RoleMemberIdsResponse(BaseModel):
    server_id: str
    role_id: str
    # Ids de usuario de los miembros que tienen el rol asignado
    user_ids: list[str]


class ServersCreatedMetricsResponse(BaseModel):
    """Notification-Audit-Metrics: servidores creados en [from, to), para las métricas del backoffice."""

    model_config = ConfigDict(populate_by_name=True)

    # ISO 8601 en UTC con "Z", el mismo período que se pidió
    from_: str = Field(alias="from")
    to: str
    # Incluye los suspendidos. Los borrados no: el borrado es físico
    servers_created: int = Field(alias="serversCreated")


class DailyCountResponse(BaseModel):
    date: str
    count: int


class ServerActivityMetricsInternalResponse(BaseModel):
    """Notification-Audit-Metrics: canales y nuevos miembros del servidor en [from, to)."""

    model_config = ConfigDict(populate_by_name=True)

    server_id: str = Field(alias="serverId")
    from_: str = Field(alias="from")
    to: str
    channel_ids: list[str] = Field(alias="channelIds")
    new_members: int = Field(alias="newMembers")
    daily_new_members: list[DailyCountResponse] = Field(alias="dailyNewMembers")


class MessageCheckRequest(BaseModel):
    # Texto del mensaje que el usuario quiere enviar
    content: str
    # Autor, para los emojis de Premium (animados y de otros servidores). Un Chat anterior no lo manda: sin él
    # valen los emojis de este servidor, animados o no
    user_id: str | None = Field(default=None, max_length=255)


class ChannelEmojiResponse(BaseModel):
    """Un emoji personalizado activo del servidor del canal, con lo que Chat guarda junto a la reacción."""

    id: uuid.UUID
    name: str
    image_url: str
    animated: bool


class MessageCheckResponse(BaseModel):
    # False si el mensaje contiene alguna palabra prohibida del servidor: Chat no lo guarda
    allowed: bool
    # Motivo para mostrarle al autor (null si allowed). No dice cuál palabra fue
    reason: str | None = None
    # Emojis personalizados del servidor que el texto usa (`<:nombre:id>`), con lo que Chat guarda en el mensaje.
    # Vacío si no usa ninguno
    emojis: list[ChannelEmojiResponse] = Field(default_factory=list)


class UserPremiumResponse(BaseModel):
    user_id: str
    premium: bool
    # ISO 8601 en UTC con "Z", o null si no tiene Premium
    premium_until: str | None = None


class UserServerEntry(BaseModel):
    """Un servidor donde está el usuario, para su expediente en el backoffice."""

    id: uuid.UUID
    name: str
    icon_url: str | None = None
    # Si es el dueño (el dueño también figura como miembro)
    is_owner: bool
    joined_at: datetime
    member_count: int
    is_suspended: bool


class UserServersResponse(BaseModel):
    """Notification-Audit-Metrics: los servidores de un usuario, del ingreso más reciente al más viejo."""

    user_id: str
    servers: list[UserServerEntry]


class CaseServerResponse(AdminServerResponse):
    """Notification-Audit-Metrics: un servidor para su expediente (lo del listado del backoffice y algo más)."""

    description: str | None = None
    boost_level: int = 0
