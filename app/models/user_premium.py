from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserPremium(Base):
    """
    Hasta cuándo un usuario tiene Premium (ADR-011 de Payments). Lo escribe el consumidor de payments.events con
    premium.activated y premium.renewed, y solo se corre hacia adelante. Premium vale mientras no pasó.
    """

    __tablename__ = "user_premium"

    # user_id es de Auth-User (otra base): sin clave foránea, como en server_members
    user_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    # UTC sin zona horaria, como el resto de las fechas del servicio
    premium_until: Mapped[datetime] = mapped_column(nullable=False)
