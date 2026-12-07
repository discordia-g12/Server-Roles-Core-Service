"""
Consumidor de payments.events: aplica server.boost_level_changed (app/services/boost_level.py y
app/workers/payments_events.py). Contra la base de tests; RabbitMQ se reemplaza por un mensaje falso.
"""

import asyncio
import contextlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models.outbox_event import OutboxEvent
from app.models.server import Server
from app.models.server_invite import ServerInvite
from app.services.boost_level import (
    BoostLevelChange,
    InvalidBoostEventError,
    apply_boost_level,
    parse_boost_level_changed,
)
from app.workers import payments_events
from tests import db_utils
from tests.boost_utils import set_boost_level
from tests.test_server_bans import headers_for

client = TestClient(app)
NOW = datetime(2026, 11, 27, 12, 0, 0)


def _create_server(owner_id: str) -> str:
    response = client.post("/api/v1/servers", data={"name": "Level Server"}, headers=headers_for(owner_id))
    assert response.status_code == 201, response.json()
    return response.json()["id"]


def _apply(server_id: str, level: int, at: datetime = NOW) -> bool:
    async def _run():
        async with db_utils.TestingSessionLocal() as db:
            return await apply_boost_level(db, BoostLevelChange(uuid.UUID(server_id), level, at))

    return asyncio.run(_run())


def _server(server_id: str) -> Server:
    async def _get():
        async with db_utils.TestingSessionLocal() as db:
            return await db.get(Server, uuid.UUID(server_id))

    return asyncio.run(_get())


def _level_events(server_id: str) -> list[dict]:
    async def _query():
        async with db_utils.TestingSessionLocal() as db:
            rows = await db.scalars(select(OutboxEvent).where(OutboxEvent.routing_key == "server.updated"))
            return [
                e.payload["changes"]
                for e in rows.all()
                if e.payload.get("server_id") == server_id and "boost_level" in e.payload["changes"]
            ]

    return asyncio.run(_query())


# ── El evento ──


def test_lee_el_evento_de_payments():
    server_id = uuid.uuid4()
    change = parse_boost_level_changed(
        {"server_id": str(server_id), "level": 2, "previous_level": 1, "occurred_at": "2026-11-27T12:00:00+00:00"}
    )
    assert change == BoostLevelChange(server_id, 2, NOW)


@pytest.mark.parametrize(
    "payload",
    [
        {"level": 1, "occurred_at": "2026-11-27T12:00:00+00:00"},
        {"server_id": "no-uuid", "level": 1, "occurred_at": "2026-11-27T12:00:00+00:00"},
        {"server_id": str(uuid.uuid4()), "level": 9, "occurred_at": "2026-11-27T12:00:00+00:00"},
        {"server_id": str(uuid.uuid4()), "level": 1, "occurred_at": "ayer"},
    ],
    ids=["sin-servidor", "id-invalido", "nivel-fuera-de-rango", "fecha-invalida"],
)
def test_un_evento_mal_formado_se_rechaza(payload):
    with pytest.raises(InvalidBoostEventError):
        parse_boost_level_changed(payload)


# ── Aplicarlo ──


def test_sube_el_nivel_y_avisa_con_server_updated():
    server_id = _create_server(str(uuid.uuid4()))

    assert _apply(server_id, 1) is True

    assert _server(server_id).boost_level == 1
    assert _level_events(server_id) == [{"boost_level": {"old": 0, "new": 1}}]


def test_el_mismo_evento_dos_veces_no_cambia_nada():
    server_id = _create_server(str(uuid.uuid4()))
    _apply(server_id, 2)

    assert _apply(server_id, 2) is False
    assert len(_level_events(server_id)) == 1


def test_un_evento_viejo_que_llega_tarde_se_ignora():
    server_id = _create_server(str(uuid.uuid4()))
    _apply(server_id, 2, at=NOW)

    # Un reintento del evento anterior (nivel 1, más viejo) no baja el nivel
    assert _apply(server_id, 1, at=NOW - timedelta(minutes=1)) is False
    assert _server(server_id).boost_level == 2


def test_un_servidor_que_ya_no_existe_se_ignora():
    assert _apply(str(uuid.uuid4()), 1) is False


def test_bajar_del_nivel_3_libera_la_invitacion_propia():
    owner = str(uuid.uuid4())
    server_id = _create_server(owner)
    set_boost_level(server_id, 3)
    code = f"lv-{uuid.uuid4().hex[:8]}"
    assert client.put(
        f"/api/v1/servers/{server_id}/vanity-invite", json={"code": code}, headers=headers_for(owner)
    ).status_code == 200

    _apply(server_id, 2, at=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=1))

    server = _server(server_id)
    assert (server.boost_level, server.vanity_invite_code) == (2, None)

    async def _invite():
        async with db_utils.TestingSessionLocal() as db:
            return await db.get(ServerInvite, code)

    assert asyncio.run(_invite()) is None


# ── El mensaje de RabbitMQ ──


class FakeMessage:
    """Lo que usa handle_message de un mensaje de aio-pika: body, routing_key, message_id y process() (ack o
    rechazo)."""

    def __init__(self, payload, routing_key: str = "server.boost_level_changed") -> None:
        self.body = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
        self.routing_key = routing_key
        self.message_id = str(uuid.uuid4())
        self.acked = False
        self.rejected = False

    @contextlib.asynccontextmanager
    async def process(self, requeue: bool = False):
        try:
            yield
        except Exception:
            self.rejected = True
            raise
        self.acked = True


def test_un_mensaje_valido_se_aplica_y_se_confirma():
    server_id = _create_server(str(uuid.uuid4()))
    message = FakeMessage({"server_id": server_id, "level": 1, "occurred_at": NOW.isoformat() + "+00:00"})

    asyncio.run(payments_events.handle_message(message, sessions=db_utils.TestingSessionLocal))

    assert message.acked and not message.rejected
    assert _server(server_id).boost_level == 1


def test_un_mensaje_invalido_se_rechaza_y_va_a_la_dlq():
    message = FakeMessage(b"no es json")

    with pytest.raises(json.JSONDecodeError):
        asyncio.run(payments_events.handle_message(message, sessions=db_utils.TestingSessionLocal))

    assert message.rejected and not message.acked


# ── Chat: el nivel en el acceso al canal ──


def test_el_acceso_interno_al_canal_trae_el_nivel_del_servidor():
    owner = str(uuid.uuid4())
    response = client.post("/api/v1/servers", data={"name": "Chat Level"}, headers=headers_for(owner))
    server = response.json()
    text_channel = next(c for c in server["channels"] if c["type"] == "text")
    set_boost_level(server["id"], 2)

    access = client.get(f"/internal/channels/{text_channel['id']}/access", params={"user_id": owner})

    assert access.status_code == 200, access.json()
    assert access.json()["boost_level"] == 2
