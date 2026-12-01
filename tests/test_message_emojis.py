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


def test_the_token_must_carry_the_emoji_name():
    owner, server_id, channel_id = _setup()
    pelota = _post(server_id, owner, "pelota").json()

    assert _check(channel_id, f"<:PELOTA:{pelota['id']}>").json()["allowed"] is True
    body = _check(channel_id, f"<:otro_nombre:{pelota['id']}>").json()

    assert body == {"allowed": False, "reason": EMOJI_UNAVAILABLE_REASON, "emojis": []}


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


def test_an_emoji_named_like_a_banned_word_can_still_be_used():
    owner, server_id, channel_id = _setup()
    palabra = _post(server_id, owner, "palabra").json()
    assert add_word(server_id, owner, "palabra").status_code in (200, 201)

    body = _check(channel_id, f"mirá <:palabra:{palabra['id']}> {'<:palabra:' + palabra['id'] + '>'}").json()

    assert body["allowed"] is True
    assert [e["name"] for e in body["emojis"]] == ["palabra"]


def test_banned_words_in_the_text_are_still_blocked_even_next_to_an_emoji():
    owner, server_id, channel_id = _setup()
    palabra = _post(server_id, owner, "palabra").json()
    assert add_word(server_id, owner, "palabra").status_code in (200, 201)

    plain = _check(channel_id, f"una palabra <:palabra:{palabra['id']}>").json()

    assert plain == {"allowed": False, "reason": BLOCKED_REASON, "emojis": []}
