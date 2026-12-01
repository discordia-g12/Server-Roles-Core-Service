import asyncio
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, Permission
from app.main import app
from app.models.outbox_event import OutboxEvent
from app.models.role import Role
from app.models.role_assignment import RoleAssignment
from app.models.server_member import ServerMember
from tests import db_utils

client = TestClient(app)

STAFF = {"x-user-id": "auth0|staff", "x-user-role": "staff"}
SUSPENDED_TYPE = "https://discordia.app/problems/server-suspended"


def headers_for(user_id: str) -> dict:
    return {"x-user-id": user_id}


def create_test_server(owner_id: str) -> str:
    response = client.post("/api/v1/servers", data={"name": "Words Server"}, headers=headers_for(owner_id))
    assert response.status_code == 201, response.json()
    return response.json()["id"]


def create_test_channel(server_id: str, owner_id: str) -> str:
    response = client.post(
        f"/api/v1/servers/{server_id}/channels",
        json={"name": "test-channel", "type": "text"},
        headers=headers_for(owner_id),
    )
    assert response.status_code == 201, response.json()
    return response.json()["id"]


def add_member(server_id: str, user_id: str) -> None:
    async def _add():
        async with db_utils.TestingSessionLocal() as db:
            member = ServerMember(server_id=uuid.UUID(server_id), user_id=user_id)
            db.add(member)
            await db.flush()
            default_role = await db.scalar(
                select(Role).where(Role.server_id == uuid.UUID(server_id), Role.is_default.is_(True))
            )
            db.add(RoleAssignment(server_member_id=member.id, role_id=default_role.id))
            await db.commit()

    asyncio.run(_add())


def add_member_with_permission(server_id: str, owner_id: str, extra: Permission) -> str:
    role = client.post(f"/api/v1/servers/{server_id}/roles", json={"name": "mod"}, headers=headers_for(owner_id))
    assert role.status_code == 201, role.json()
    role_id = role.json()["id"]
    patch = client.patch(
        f"/api/v1/servers/{server_id}/roles/{role_id}/permissions",
        json={"new_permissions_bitmask": int(DEFAULT_ROLE_PERMISSIONS | extra)},
        headers=headers_for(owner_id),
    )
    assert patch.status_code == 200, patch.json()
    user_id = str(uuid.uuid4())
    add_member(server_id, user_id)
    assign = client.put(
        f"/api/v1/servers/{server_id}/roles/{role_id}/members/{user_id}", headers=headers_for(owner_id)
    )
    assert assign.status_code == 204, assign.json()
    return user_id


def add_word(server_id: str, user_id: str, word: str):
    return client.post(
        f"/api/v1/servers/{server_id}/banned-words", json={"word": word}, headers=headers_for(user_id)
    )


def check(channel_id: str, content: str):
    return client.post(f"/internal/channels/{channel_id}/check-message", json={"content": content})


def test_owner_adds_and_lists_words():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)

    response = add_word(server_id, owner, "  Mala   Palabra ")
    assert response.status_code == 201, response.json()
    assert response.json()["word"] == "Mala Palabra"
    assert response.json()["created_by"] == owner

    listing = client.get(f"/api/v1/servers/{server_id}/banned-words", headers=headers_for(owner))
    assert listing.status_code == 200
    assert [w["word"] for w in listing.json()] == ["Mala Palabra"]


def test_duplicate_ignores_case_and_accents():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    assert add_word(server_id, owner, "canción").status_code == 201
    assert add_word(server_id, owner, "CANCION").status_code == 409


def test_blank_word_is_rejected():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    assert add_word(server_id, owner, "   ").status_code == 422
    assert add_word(server_id, owner, "x" * 101).status_code == 422


def test_member_without_permission_cannot_manage_words():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    member = str(uuid.uuid4())
    add_member(server_id, member)

    assert add_word(server_id, member, "mala").status_code == 403
    assert client.get(f"/api/v1/servers/{server_id}/banned-words", headers=headers_for(member)).status_code == 403


def test_non_member_cannot_manage_words():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    assert add_word(server_id, str(uuid.uuid4()), "mala").status_code == 403


def test_unauthenticated_request_returns_401():
    server_id = create_test_server(str(uuid.uuid4()))
    assert client.get(f"/api/v1/servers/{server_id}/banned-words").status_code == 401


def test_unknown_server_returns_404():
    assert client.get(f"/api/v1/servers/{uuid.uuid4()}/banned-words", headers=headers_for("u")).status_code == 404


def test_moderator_with_manage_messages_can_manage_words():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    moderator = add_member_with_permission(server_id, owner, Permission.MANAGE_MESSAGES)

    created = add_word(server_id, moderator, "mala")
    assert created.status_code == 201, created.json()
    deleted = client.delete(
        f"/api/v1/servers/{server_id}/banned-words/{created.json()['id']}", headers=headers_for(moderator)
    )
    assert deleted.status_code == 204


def test_administrator_role_can_manage_words():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    admin = add_member_with_permission(server_id, owner, Permission.ADMINISTRATOR)
    assert add_word(server_id, admin, "mala").status_code == 201


def test_delete_unknown_word_returns_404():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    response = client.delete(
        f"/api/v1/servers/{server_id}/banned-words/{uuid.uuid4()}", headers=headers_for(owner)
    )
    assert response.status_code == 404


def test_delete_word_of_another_server_returns_404():
    owner = str(uuid.uuid4())
    server_a = create_test_server(owner)
    server_b = create_test_server(owner)
    word_id = add_word(server_a, owner, "mala").json()["id"]
    response = client.delete(f"/api/v1/servers/{server_b}/banned-words/{word_id}", headers=headers_for(owner))
    assert response.status_code == 404


def test_message_with_banned_word_is_blocked_with_reason():
    """CA 1: el mensaje no se envía y se le informa el motivo al autor."""
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    add_word(server_id, owner, "mala")

    response = check(channel_id, "Qué MALA onda, che")
    assert response.status_code == 200
    assert response.json()["allowed"] is False
    assert response.json()["reason"]
    assert "mala" not in response.json()["reason"].lower()


def test_message_without_banned_word_is_allowed():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    add_word(server_id, owner, "mala")

    response = check(channel_id, "Todo bien por acá")
    assert response.status_code == 200
    assert response.json() == {"allowed": True, "reason": None, "emojis": []}


def test_matches_whole_words_only_and_ignores_accents():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    add_word(server_id, owner, "mala")
    add_word(server_id, owner, "canción")

    assert check(channel_id, "me gustan los malabares").json()["allowed"] is True
    assert check(channel_id, "una cancion nueva").json()["allowed"] is False
    assert check(channel_id, "dijo: mala!").json()["allowed"] is False


def test_server_without_list_allows_everything():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    assert check(channel_id, "cualquier cosa").json()["allowed"] is True


def test_list_changes_apply_to_next_messages():
    """CA 2: la lista actualizada se aplica a los mensajes enviados a partir de ese momento."""
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)

    assert check(channel_id, "hola mala").json()["allowed"] is True

    word_id = add_word(server_id, owner, "mala").json()["id"]
    assert check(channel_id, "hola mala").json()["allowed"] is False

    client.delete(f"/api/v1/servers/{server_id}/banned-words/{word_id}", headers=headers_for(owner))
    assert check(channel_id, "hola mala").json()["allowed"] is True


def test_lists_are_per_server():
    owner = str(uuid.uuid4())
    server_a = create_test_server(owner)
    server_b = create_test_server(owner)
    channel_b = create_test_channel(server_b, owner)
    add_word(server_a, owner, "mala")

    assert check(channel_b, "mala").json()["allowed"] is True


def test_check_message_unknown_channel_returns_404():
    assert check(str(uuid.uuid4()), "hola").status_code == 404


def test_changes_emit_outbox_event():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    add_word(server_id, owner, "mala")

    async def _events():
        async with db_utils.TestingSessionLocal() as db:
            rows = await db.scalars(
                select(OutboxEvent).where(OutboxEvent.routing_key == "server.banned_words_updated")
            )
            return [row.payload for row in rows]

    payloads = asyncio.run(_events())
    assert any(p["server_id"] == server_id for p in payloads)


def suspend(server_id: str):
    response = client.post(
        f"/api/v1/admin/servers/{server_id}/suspension", json={"reason": "denuncia"}, headers=STAFF
    )
    assert response.status_code in (200, 201), response.json()


def test_suspended_server_blocks_banned_words_routes_even_for_owner():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    suspend(server_id)

    response = client.get(f"/api/v1/servers/{server_id}/banned-words", headers=headers_for(owner))
    assert response.status_code == 403
    assert response.json()["type"] == SUSPENDED_TYPE
    assert add_word(server_id, owner, "mala").json()["type"] == SUSPENDED_TYPE


def test_suspended_server_check_message_returns_403():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    suspend(server_id)

    response = check(channel_id, "hola")
    assert response.status_code == 403
    assert response.json()["type"] == SUSPENDED_TYPE
