import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.category import Category
    from app.models.channel import Channel


class Server(Base):
    __tablename__ = "servers"
    __table_args__ = (CheckConstraint("boost_level BETWEEN 0 AND 3", name="boost_level_valid"),)

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon_url: Mapped[str | None] = mapped_column(String, nullable=True)
    banner_url: Mapped[str | None] = mapped_column(String, nullable=True)
    # Indexado: el backoffice cuenta los servidores creados por período (/internal/metrics/servers)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False, index=True)
    updated_at: Mapped[datetime | None] = mapped_column(onupdate=func.now(), nullable=True)
    # Suspensión por el staff de la plataforma (docs/ADR-002-suspension-de-servidores.md): cuándo, quién y por
    # qué. Vacíos si no está suspendido. El contenido no se toca: al levantarla todo vuelve como estaba
    suspended_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    suspended_by: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    suspension_reason: Mapped[str | None] = mapped_column(String(512), nullable=True, default=None)
    # Nivel de boost (0 a 3). Lo decide Payments: llega con server.boost_level_changed (app/workers/payments_events.py)
    # y habilita los beneficios de app/core/boosts.py. boost_level_updated_at es la hora del último evento aplicado:
    # uno más viejo que llegue después (RabbitMQ no garantiza el orden entre reintentos) se ignora
    boost_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")
    boost_level_updated_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    # Código de la invitación propia (vanity URL, nivel 3). La invitación es una fila de server_invites con
    # is_vanity; acá va copiado para devolverlo con el servidor sin otra consulta. Se escriben juntos
    vanity_invite_code: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)

    @property
    def is_suspended(self) -> bool:
        return self.suspended_at is not None

    channels: Mapped[list["Channel"]] = relationship(
        "Channel",
        lazy="selectin",
        order_by="Channel.position",
        viewonly=False,
        cascade="all, delete",
        passive_deletes=True,
    )
    categories: Mapped[list["Category"]] = relationship(
        "Category",
        lazy="selectin",
        order_by="Category.position",
        viewonly=False,
        cascade="all, delete",
        passive_deletes=True,
    )