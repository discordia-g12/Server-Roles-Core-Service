"""check-message con emojis personalizados: `<:nombre:id>` tiene que ser un emoji activo del servidor del canal."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core import emojis as emoji_rules
from app.core.emojis import extract_emoji_ids
from app.main import app
from app.services.banned_word import BLOCKED_REASON, EMOJI_UNAVAILABLE_REASON
from tests.test_banned_words import add_word, create_test_channel, create_test_server
from tests.test_server_emojis import _delete, _post

client = TestClient(app)


@pytest.fixture(autouse=True)
def fixed_base(monkeypatch):
    monkeypatch.setattr(emoji_rules, "EMOJI_BASE_SLOTS", 5)


def _check(channel_id: str, content: str):
    return client.post(f"/internal/channels/{channel_id}/check-message", json={"content": content})


def _setup():
    owner = str(uuid.uuid4())
    server_id = create_test_server(owner)
    channel_id = create_test_channel(server_id, owner)
    return owner, server_id, channel_id


def test_extract_emoji_ids_reads_static_and_animated_tokens_once_and_in_order():
    first, second = uuid.uuid4(), uuid.uuid4()
    text = f"hola <:uno:{first}> y <a:dos:{second}> otra vez <:uno:{first}> <:mal:no-es-un-uuid> :suelto:"
    assert extract_emoji_ids(text) == [first, second]
    assert extract_emoji_ids("sin emojis") == []


def test_message_without_emojis_returns_an_empty_list():
    _, _, channel_id = _setup()

    response = _check(channel_id, "hola")

    assert response.status_code == 200
    assert response.json() == {"allowed": True, "reason": None, "emojis": []}


def test_returns_the_server_emojis_used_by_the_message():
    owner, server_id, channel_id = _setup()
    pelota = _post(server_id, owner, "pelota").json()
    gol = _post(server_id, owner, "gol").json()

    response = _check(channel_id, f"golazo <:pelota:{pelota['id']}> <:gol:{gol['id']}> <:pelota:{pelota['id']}>")

    body = response.json()
    assert body["allowed"] is True
    assert [e["id"] for e in body["emojis"]] == [pelota["id"], gol["id"]]
    assert body["emojis"][0] == {
        "id": pelota["id"],
        "name": "pelota",
        "image_url": pelota["image_url"],
        "animated": False,
    }


def test_the_emoji_is_identified_by_id_not_by_the_name_in_the_token():
    owner, server_id, channel_id = _setup()
    pelota = _post(server_id, owner, "pelota").json()

    body = _check(channel_id, f"<:otro_nombre:{pelota['id']}>").json()

    assert body["allowed"] is True
    assert body["emojis"][0]["name"] == "pelota"


def test_rejects_a_deleted_emoji():
    owner, server_id, channel_id = _setup()
    pelota = _post(server_id, owner, "pelota").json()
    assert _delete(server_id, pelota["id"], owner).status_code == 204

    body = _check(channel_id, f"<:pelota:{pelota['id']}>").json()

    assert body == {"allowed": False, "reason": EMOJI_UNAVAILABLE_REASON, "emojis": []}


def test_rejects_an_emoji_of_another_server_and_an_unknown_one():
    _, _, channel_id = _setup()
    other_owner = str(uuid.uuid4())
    foreign = _post(create_test_server(other_owner), other_owner, "ajeno").json()

    assert _check(channel_id, f"<:ajeno:{foreign['id']}>").json()["reason"] == EMOJI_UNAVAILABLE_REASON
    assert _check(channel_id, f"<:fantasma:{uuid.uuid4()}>").json()["reason"] == EMOJI_UNAVAILABLE_REASON


def test_banned_words_are_still_checked_first_and_also_inside_the_token_name():
    owner, server_id, channel_id = _setup()
    pelota = _post(server_id, owner, "pelota").json()
    assert add_word(server_id, owner, "mala").status_code in (200, 201)

    plain = _check(channel_id, f"mala <:pelota:{pelota['id']}>").json()
    in_name = _check(channel_id, f"<:mala:{pelota['id']}>").json()

    assert plain == {"allowed": False, "reason": BLOCKED_REASON, "emojis": []}
    assert in_name["allowed"] is False and in_name["reason"] == BLOCKED_REASON
