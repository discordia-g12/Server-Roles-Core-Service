"""Endpoints internos para los expedientes del backoffice (los consulta Notification-Audit-Metrics)."""

import uuid
from datetime import datetime

from sqlalchemy import update

from app.models.server import Server
from tests.test_internal_access import _run, add_member, client, create_server


def suspend(server_id: str) -> None:
    async def _suspend(db):
        await db.execute(
            update(Server)
            .where(Server.id == uuid.UUID(server_id))
            .values(suspended_at=datetime(2026, 1, 2), suspended_by="auth0|staff", suspension_reason="spam")
        )
        await db.commit()

    _run(_suspend)


class TestUserServers:
    def test_lists_the_servers_of_each_user(self):
        owner = str(uuid.uuid4())
        owned_id, _ = create_server(owner)
        other_id, _ = create_server(str(uuid.uuid4()))
        member_user_id, _ = add_member(other_id)
        response = client.get(f"/internal/users/{member_user_id}/servers")
        assert response.status_code == 200, response.json()
        assert [s["id"] for s in response.json()["servers"]] == [other_id]

        owner_servers = client.get(f"/internal/users/{owner}/servers").json()
        assert owner_servers["user_id"] == owner
        assert len(owner_servers["servers"]) == 1
        entry = owner_servers["servers"][0]
        assert entry["id"] == owned_id
        assert entry["is_owner"] is True
        assert entry["member_count"] == 1
        assert entry["is_suspended"] is False
        assert entry["joined_at"]

    def test_member_is_not_owner_and_suspension_is_reported(self):
        server_id, _ = create_server(str(uuid.uuid4()))
        user_id, _ = add_member(server_id)
        suspend(server_id)

        entry = client.get(f"/internal/users/{user_id}/servers").json()["servers"][0]

        assert entry["is_owner"] is False
        assert entry["member_count"] == 2
        assert entry["is_suspended"] is True

    def test_unknown_user_has_no_servers(self):
        response = client.get(f"/internal/users/{uuid.uuid4()}/servers")

        assert response.status_code == 200
        assert response.json()["servers"] == []


class TestServerSummary:
    def test_summary_with_owner_members_and_boost(self):
        owner = str(uuid.uuid4())
        server_id, _ = create_server(owner)
        add_member(server_id)

        response = client.get(f"/internal/servers/{server_id}/summary")

        assert response.status_code == 200, response.json()
        body = response.json()
        assert body["id"] == server_id
        assert body["owner_id"] == owner
        assert body["member_count"] == 2
        assert body["boost_level"] == 0
        assert body["is_suspended"] is False

    def test_summary_of_a_suspended_server(self):
        server_id, _ = create_server(str(uuid.uuid4()))
        suspend(server_id)

        body = client.get(f"/internal/servers/{server_id}/summary").json()

        assert body["is_suspended"] is True
        assert body["suspended_by"] == "auth0|staff"
        assert body["suspension_reason"] == "spam"

    def test_unknown_server_is_404(self):
        assert client.get(f"/internal/servers/{uuid.uuid4()}/summary").status_code == 404
