import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base


class ServerEmoji(Base):
    # Al eliminarlo la imagen queda en el storage asi las reacciones que la usan siguen viendose igual

    __tablename__ = "server_emojis"
    __table_args__ = (
        # El nombre es único entre los emojis activos del servidor: uno eliminado libera el nombre
        Index(
            "uq_server_emojis_server_id_normalized_name_active",
            "server_id",
            "normalized_name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    server_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("servers.id", ondelete="CASCADE"), nullable=False, index=True
    )

    name: Mapped[str] = mapped_column(String(32), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(32), nullable=False)
    image_url: Mapped[str] = mapped_column(String(500), nullable=False)
    # Animado (GIF o WebP animado): usarlo en mensajes y reacciones es beneficio del Plan Premium (lo aplica Chat)
    animated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
