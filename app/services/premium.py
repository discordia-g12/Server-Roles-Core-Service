"""
Premium de cada usuario (ADR-011 de Payments). Payments lo decide y publica premium.activated y premium.renewed en
payments.events con `premium_until`; el consumidor (app/workers/payments_events.py) llama a apply_premium.

Acá se usa para los beneficios que aplica Server-Roles: emojis animados y emojis de otros servidores en mensajes y
reacciones (app/services/server_emoji.py). Chat lo lee de /internal para el límite de adjuntos.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_premium import UserPremium

PREMIUM_ROUTING_KEYS = ("premium.activated", "premium.renewed")


class InvalidPremiumEventError(ValueError):
    """El evento no tiene la forma esperada: no se reintenta (va a la DLQ)."""


@dataclass(frozen=True)
class PremiumPeriod:
    user_id: str
    # UTC sin zona horaria, como el resto de las fechas del servicio
    premium_until: datetime


def _utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo is not None else value


def parse_premium_event(payload: dict) -> PremiumPeriod:
    """El cuerpo de premium.activated y premium.renewed (lo arma Payments, app/services/premium.py)."""
    try:
        user_id = str(payload["user_id"]).strip()
        premium_until = datetime.fromisoformat(str(payload["premium_until"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidPremiumEventError(f"Evento de Premium inválido: {exc}") from exc
    if not user_id or len(user_id) > 255:
        raise InvalidPremiumEventError("user_id inválido")
    return PremiumPeriod(user_id, _utc_naive(premium_until))


async def apply_premium(db: AsyncSession, period: PremiumPeriod) -> None:
    """
    Guarda hasta cuándo tiene Premium, quedándose con la fecha mayor: un evento repetido o viejo no lo acorta, así
    que no hace falta ordenarlos. Cancelar o vencer no manda nada: Premium termina solo al pasar la fecha.
    """
    statement = insert(UserPremium).values(user_id=period.user_id, premium_until=period.premium_until)
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[UserPremium.user_id],
            set_={"premium_until": func.greatest(UserPremium.premium_until, statement.excluded.premium_until)},
        )
    )
    await db.commit()


async def premium_until(db: AsyncSession, user_id: str) -> datetime | None:
    """Hasta cuándo tiene Premium, o None si no lo tiene (nunca lo tuvo o ya venció)."""
    until = await db.scalar(select(UserPremium.premium_until).where(UserPremium.user_id == user_id))
    if until is None or until <= datetime.now(UTC).replace(tzinfo=None):
        return None
    return until


async def is_premium(db: AsyncSession, user_id: str) -> bool:
    return await premium_until(db, user_id) is not None
