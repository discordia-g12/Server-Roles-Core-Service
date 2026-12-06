"""
Premium de los usuarios (ADR-011 de Payments): el consumidor guarda `premium_until` de premium.activated y
premium.renewed, y con eso se aplican los beneficios de emojis (animados y de otros servidores) y Chat lee si
tiene Premium para el límite de adjuntos. Contra la base de tests; RabbitMQ se reemplaza por un mensaje falso.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.core import emojis as emoji_rules
from app.main import app
from app.models.server_emoji import ServerEmoji
from app.models.user_premium import UserPremium
from app.services.banned_word import EMOJI_UNAVAILABLE_REASON, PREMIUM_EMOJI_REASON
from app.services.premium import InvalidPremiumEventError, PremiumPeriod, apply_premium, parse_premium_event
from app.workers import payments_events
from tests import db_utils
from tests.test_banned_words import create_test_channel, create_test_server
from tests.test_boost_level_events import FakeMessage
from tests.test_internal_mentions import join
from tests.test_server_emojis import _post

client = TestClient(app)
PREMIUM_REQUIRED_TYPE = "https://discordia.app/problems/premium-required"


@pytest.fixture(autouse=True)
def fixed_base(monkeypatch):
    monkeypatch.setattr(emoji_rules, "EMOJI_BASE_SLOTS", 5)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _run(coro_fn):
    async def _go():
        async with db_utils.TestingSessionLocal() as db:
            return await coro_fn(db)

    return asyncio.run(_go())


def give_premium(user_id: str, until: datetime | None = None) -> None:
    until = until or _now() + timedelta(days=30)
    _run(lambda db: apply_premium(db, PremiumPeriod(user_id, until)))


def stored_until(user_id: str) -> datetime | None:
    async def _get(db):
        row = await db.get(UserPremium, user_id)
        return row.premium_until if row else None

    return _run(_get)


def make_animated(emoji_id: str) -> None:
    async def _set(db):
        await db.execute(update(ServerEmoji).where(ServerEmoji.id == uuid.UUID(emoji_id)).values(animated=True))
        await db.commit()

    _run(_set)


def setup_servers():
    """Un usuario en dos servidores (el del canal y otro), cada uno con un emoji, y un servidor ajeno."""
    user = str(uuid.uuid4())
    server_id = create_test_server(user)
    channel_id = create_test_channel(server_id, user)
    here = _post(server_id, user, name="aca").json()

    other_owner = str(uuid.uuid4())
    other_server = create_test_server(other_owner)
    join(other_server, user)
    mine_elsewhere = _post(other_server, other_owner, name="otro").json()

    stranger = str(uuid.uuid4())
    foreign = _post(create_test_server(stranger), stranger, name="ajeno").json()
    return user, channel_id, here, mine_elsewhere, foreign


def token(emoji: dict) -> str:
    return f"<:{emoji['name']}:{emoji['id']}>"


def check(channel_id: str, content: str, user_id: str | None = None):
    body = {"content": content} if user_id is None else {"content": content, "user_id": user_id}
    response = client.post(f"/internal/channels/{channel_id}/check-message", json=body)
    assert response.status_code == 200, response.json()
    return response.json()


def react(channel_id: str, emoji: dict, user_id: str | None = None):
    params = {"user_id": user_id} if user_id else {}
    return client.get(f"/internal/channels/{channel_id}/emojis/{emoji['id']}", params=params)


# ── El evento ──


def test_lee_el_evento_de_payments():
    period = parse_premium_event(
        {"event": "premium.activated", "user_id": "u1", "plan": "monthly", "premium_until": "2027-01-06T12:00:00+00:00"}
    )
    assert period == PremiumPeriod("u1", datetime(2027, 1, 6, 12, 0, 0))


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"user_id": "u1"},
        {"user_id": "u1", "premium_until": "mañana"},
        {"user_id": "", "premium_until": "2027-01-06"},
    ],
)
def test_un_evento_mal_formado_se_rechaza(payload):
    with pytest.raises(InvalidPremiumEventError):
        parse_premium_event(payload)


def test_se_queda_con_la_fecha_mayor():
    user = str(uuid.uuid4())
    later = _now() + timedelta(days=60)
    give_premium(user, later)

    # Un evento viejo que llega tarde (o repetido) no acorta Premium
    give_premium(user, _now() + timedelta(days=30))
    assert stored_until(user) == later

    renewed = later + timedelta(days=30)
    give_premium(user, renewed)
    assert stored_until(user) == renewed


@pytest.mark.parametrize("routing_key", ["premium.activated", "premium.renewed"])
def test_un_mensaje_de_premium_se_aplica_y_se_confirma(routing_key):
    user = str(uuid.uuid4())
    until = _now() + timedelta(days=30)
    message = FakeMessage({"user_id": user, "premium_until": until.isoformat() + "+00:00"}, routing_key=routing_key)

    asyncio.run(payments_events.handle_message(message, sessions=db_utils.TestingSessionLocal))

    assert message.acked and not message.rejected
    assert stored_until(user) == until


def test_un_mensaje_con_otra_routing_key_va_a_la_dlq():
    message = FakeMessage({"user_id": "u1"}, routing_key="points.purchased")

    with pytest.raises(ValueError):
        asyncio.run(payments_events.handle_message(message, sessions=db_utils.TestingSessionLocal))

    assert message.rejected


# ── Lo que lee Chat ──


def test_el_acceso_al_canal_dice_si_el_usuario_tiene_premium():
    user, channel_id, *_ = setup_servers()
    url = f"/internal/channels/{channel_id}/access"

    assert client.get(url, params={"user_id": user}).json()["premium"] is False
    give_premium(user)
    assert client.get(url, params={"user_id": user}).json()["premium"] is True


def test_premium_de_un_usuario_para_los_mensajes_directos():
    user = str(uuid.uuid4())
    assert client.get(f"/internal/users/{user}/premium").json() == {
        "user_id": user,
        "premium": False,
        "premium_until": None,
    }

    give_premium(user, datetime(2099, 1, 1, 12, 0, 0))
    assert client.get(f"/internal/users/{user}/premium").json() == {
        "user_id": user,
        "premium": True,
        "premium_until": "2099-01-01T12:00:00.000Z",
    }


def test_premium_vencido_no_cuenta():
    user = str(uuid.uuid4())
    give_premium(user, _now() - timedelta(minutes=1))
    assert client.get(f"/internal/users/{user}/premium").json()["premium"] is False


# ── Emojis en mensajes ──


def test_sin_premium_solo_los_emojis_estaticos_del_servidor():
    user, channel_id, here, mine_elsewhere, foreign = setup_servers()

    assert check(channel_id, f"hola {token(here)}", user)["allowed"] is True
    assert check(channel_id, token(mine_elsewhere), user) == {
        "allowed": False,
        "reason": PREMIUM_EMOJI_REASON,
        "emojis": [],
    }
    assert check(channel_id, token(foreign), user)["reason"] == EMOJI_UNAVAILABLE_REASON

    make_animated(here["id"])
    assert check(channel_id, token(here), user)["reason"] == PREMIUM_EMOJI_REASON


def test_con_premium_animados_y_de_otros_servidores_propios():
    user, channel_id, here, mine_elsewhere, foreign = setup_servers()
    make_animated(here["id"])
    give_premium(user)

    result = check(channel_id, f"{token(here)} y {token(mine_elsewhere)}", user)

    assert result["allowed"] is True
    assert [(e["id"], e["animated"]) for e in result["emojis"]] == [(here["id"], True), (mine_elsewhere["id"], False)]
    # Uno de un servidor del que no es miembro sigue sin estar disponible
    assert check(channel_id, token(foreign), user)["reason"] == EMOJI_UNAVAILABLE_REASON


def test_un_chat_anterior_sin_user_id_mantiene_la_regla_de_antes():
    _, channel_id, here, mine_elsewhere, _ = setup_servers()
    make_animated(here["id"])

    assert check(channel_id, token(here))["allowed"] is True
    assert check(channel_id, token(mine_elsewhere))["reason"] == EMOJI_UNAVAILABLE_REASON


# ── Emojis en reacciones ──


def test_reaccion_animada_o_de_otro_servidor_sin_premium_es_403():
    user, channel_id, here, mine_elsewhere, foreign = setup_servers()
    make_animated(here["id"])

    for emoji in (here, mine_elsewhere):
        response = react(channel_id, emoji, user)
        assert response.status_code == 403
        assert response.json()["type"] == PREMIUM_REQUIRED_TYPE
    assert react(channel_id, foreign, user).status_code == 404


def test_reaccion_con_premium():
    user, channel_id, here, mine_elsewhere, foreign = setup_servers()
    make_animated(here["id"])
    give_premium(user)

    assert react(channel_id, here, user).json()["animated"] is True
    assert react(channel_id, mine_elsewhere, user).json()["id"] == mine_elsewhere["id"]
    assert react(channel_id, foreign, user).status_code == 404
