"""GET /internal/servers/{id}/moderator-ids: a quién le llega un reporte nuevo del servidor."""

import uuid

from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, Permission
from app.models.role import Role
from app.models.role_assignment import RoleAssignment
from tests.test_internal_access import _run, add_member, client, create_server


def give_role(server_id: str, member_row_id: str, bitmask: int) -> None:
    async def _give(db):
        role = Role(server_id=uuid.UUID(server_id), name=f"rol-{uuid.uuid4().hex[:6]}", permissions_bitmask=bitmask)
        db.add(role)
        await db.flush()
        db.add(RoleAssignment(server_member_id=uuid.UUID(member_row_id), role_id=role.id))
        await db.commit()

    _run(_give)


def moderator_ids(server_id: str):
    return client.get(f"/internal/servers/{server_id}/moderator-ids")


def test_owner_and_members_with_moderation_permissions():
    owner = str(uuid.uuid4())
    server_id, _ = create_server(owner)
    plain_user, _ = add_member(server_id)
    kicker, kicker_row = add_member(server_id)
    give_role(server_id, kicker_row, int(Permission.KICK_MEMBERS))
    auditor, auditor_row = add_member(server_id)
    give_role(server_id, auditor_row, int(Permission.VIEW_AUDIT_LOG))
    admin, admin_row = add_member(server_id)
    give_role(server_id, admin_row, int(Permission.ADMINISTRATOR))

    response = moderator_ids(server_id)

    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["server_id"] == server_id
    assert set(body["user_ids"]) == {owner, kicker, auditor, admin}
    assert plain_user not in body["user_ids"]


def test_a_role_without_moderation_bits_does_not_count():
    server_id, _ = create_server(str(uuid.uuid4()))
    member, row = add_member(server_id)
    give_role(server_id, row, int(DEFAULT_ROLE_PERMISSIONS | Permission.MANAGE_CHANNELS))

    assert member not in moderator_ids(server_id).json()["user_ids"]


def test_only_the_owner_when_nobody_else_moderates():
    owner = str(uuid.uuid4())
    server_id, _ = create_server(owner)
    add_member(server_id)

    assert moderator_ids(server_id).json()["user_ids"] == [owner]


def test_unknown_server_is_404():
    assert moderator_ids(str(uuid.uuid4())).status_code == 404
