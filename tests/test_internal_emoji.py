"""Chat valida con este endpoint que el emoji de una reacción sea un emoji activo del servidor del canal."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core import emojis as emoji_rules
from app.main import app
from tests.test_banned_words import SUSPENDED_TYPE, create_test_channel, create_test_server, suspend
from tests.test_server_emojis import _delete, _post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fixed_base(monkeypatch):
    monkeypatch.setattr(emoji_rules, "EMOJI_BASE_SLOTS", 5)


def _lookup(channel_id: str, emoji_id: str):
    return client.get(f"/internal/channels/{channel_id}/emojis/{emoji_id}")


def _setup():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    emoji = _post(server_id, owner).json()
    return owner, server_id, channel_id, emoji


def test_returns_active_emoji_of_the_channel_server():
    _, _, channel_id, emoji = _setup()

    response = _lookup(channel_id, emoji["id"])

    assert response.status_code == 200
    assert response.json() == {
        "id": emoji["id"],
        "name": "pelota",
        "image_url": emoji["image_url"],
        "animated": False,
    }


def test_deleted_emoji_is_not_found():
    owner, server_id, channel_id, emoji = _setup()
    assert _delete(server_id, emoji["id"], owner).status_code == 204

    assert _lookup(channel_id, emoji["id"]).status_code == 404


def test_emoji_of_another_server_is_not_found():
    _, _, channel_id, _ = _setup()
    other_owner = str(uuid.uuid4())
    other_server = create_test_server(other_owner)
    foreign = _post(other_server, other_owner).json()

    assert _lookup(channel_id, foreign["id"]).status_code == 404


def test_unknown_emoji_and_unknown_channel_are_not_found():
    _, _, channel_id, emoji = _setup()

    assert _lookup(channel_id, str(uuid.uuid4())).status_code == 404
    assert _lookup(str(uuid.uuid4()), emoji["id"]).status_code == 404


def test_suspended_server_returns_403():
    _, server_id, channel_id, emoji = _setup()
    suspend(server_id)

    response = _lookup(channel_id, emoji["id"])

    assert response.status_code == 403
    assert response.json()["type"] == SUSPENDED_TYPE
