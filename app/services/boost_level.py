"""
Nivel de boost de un servidor (ADR-001 de Payments §2.10). Payments lo decide y lo publica con
server.boost_level_changed en payments.events; el consumidor (app/workers/payments_events.py) llama a
apply_boost_level.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.boosts import MAX_BOOST_LEVEL, VANITY_INVITE_LEVEL
from app.models.server import Server
from app.repositories.server import ServerRepository

logger = logging.getLogger(__name__)


class InvalidBoostEventError(ValueError):
    """El evento no tiene la forma esperada: no se reintenta (va a la DLQ)."""


@dataclass(frozen=True)
class BoostLevelChange:
    server_id: uuid.UUID
    level: int
    # Cuándo pasó en Payments: ordena los eventos (un reintento viejo no pisa uno nuevo)
    occurred_at: datetime


def parse_boost_level_changed(payload: dict) -> BoostLevelChange:
    """El cuerpo de server.boost_level_changed (lo arma Payments, app/services/boosts.py)."""
    try:
        server_id = uuid.UUID(str(payload["server_id"]))
        level = int(payload["level"])
        occurred_at = datetime.fromisoformat(str(payload["occurred_at"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidBoostEventError(f"server.boost_level_changed inválido: {exc}") from exc
    if not 0 <= level <= MAX_BOOST_LEVEL:
        raise InvalidBoostEventError(f"Nivel fuera de rango: {level}")
    # La base guarda UTC sin zona horaria (como el resto de las fechas del servicio)
    if occurred_at.tzinfo is not None:
        occurred_at = occurred_at.astimezone(UTC).replace(tzinfo=None)
    return BoostLevelChange(server_id, level, occurred_at)


async def apply_boost_level(db: AsyncSession, change: BoostLevelChange, repo: ServerRepository | None = None) -> bool:
    """
    Aplica el nivel al servidor. Devuelve True si cambió. Idempotente: el mismo evento dos veces, o uno más viejo
    que el último aplicado, no hace nada. Al cambiar avisa con server.updated (Chat lo reenvía a los miembros y los
    clientes vuelven a pedir el servidor). Si baja del nivel 3, la invitación propia se borra y el código queda libre.
    """
    repo = repo or ServerRepository()
    server: Server | None = await repo.get_server_by_id(db, change.server_id)
    if server is None:
        # Se borró el servidor: no hay nada que aplicar
        logger.info("Nivel de boost para un servidor que no existe (%s): se ignora", change.server_id)
        return False
    if server.boost_level_updated_at is not None and change.occurred_at <= server.boost_level_updated_at:
        logger.info("Evento de nivel viejo para %s (%s): se ignora", change.server_id, change.occurred_at)
        return False

    # La hora va directo al servidor: update_server copia cada cambio al evento server.updated (JSON)
    server.boost_level_updated_at = change.occurred_at
    if change.level == server.boost_level:
        # Mismo nivel (p. ej. un evento repetido con otra hora): solo se anota la hora, sin avisar a nadie
        await db.commit()
        return False

    changes: dict = {"boost_level": change.level}
    if change.level < VANITY_INVITE_LEVEL and server.vanity_invite_code is not None:
        await repo.delete_vanity_invites(db, server.id)
        changes["vanity_invite_code"] = None
    await repo.update_server(db, server, changes)
    return True
